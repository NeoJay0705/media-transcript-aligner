"""T-T2: translation + settings UI in Chromium, real backend, fake Gemini upstream."""

import json
import threading
import time

import httpx
import pytest

from tests.e2e.helpers import PLAYER_VIDEO_ID, player_sentences, seed_video

pytestmark = pytest.mark.e2e

KEY = "sk-test-SECRET-key-9876"


class FakeUpstream:
    """httpx.MockTransport handler: records requests, replies per `status` / `content`."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.auth: list[str | None] = []  # Authorization header of each request
        self.models: list[str] = []  # "model" of each request
        self.status = 200
        self.content = "譯文一"
        self.gate: threading.Event | None = None  # when set, replies wait until it is set

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        self.auth.append(request.headers.get("Authorization"))
        self.models.append(body["model"])
        if self.gate is not None:
            assert self.gate.wait(10), "test gate timeout"
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": "fake failure"}})
        return httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": self.content}}]}
        )

    def system_message(self, n: int = -1) -> str:
        return self.requests[n]["messages"][0]["content"]

    def user_message(self, n: int = -1) -> str:
        return self.requests[n]["messages"][1]["content"]


@pytest.fixture
def upstream():
    return FakeUpstream()


@pytest.fixture
def seeded(data_dir, audio_fixture):
    audio, duration = audio_fixture
    sentences = player_sentences(duration)
    seed_video(
        data_dir,
        PLAYER_VIDEO_ID,
        title="Fixture talk",
        duration=duration,
        sentences=sentences,
        audio=audio,
    )
    return sentences


@pytest.fixture
def server(seeded, start_server, upstream):
    return start_server(
        llm_transport=httpx.MockTransport(upstream),
        gemini_base_url="http://fake.invalid/v1beta/openai",
    )


@pytest.fixture
def keyed_server(server, new_page):
    """Server with an API key already stored (set through the real PUT /api/settings)."""
    page = new_page()
    res = page.request.put(f"{server.url}/api/settings", data={"api_key": KEY, "model": "fake-m"})
    assert res.ok
    return server


@pytest.fixture
def player(keyed_server, new_page):
    page = new_page()
    page.goto(f"{keyed_server.url}/#/v/{PLAYER_VIDEO_ID}")
    page.wait_for_selector(".row")
    return page


def row(i):
    return f'.row[data-idx="{i}"]'


def button_text(page, i):
    return page.inner_text(f"{row(i)} .tr-btn")


def translation(page, i):
    return page.inner_text(f"{row(i)} .tr-text")


def error_text(page, i):
    return page.inner_text(f"{row(i)} .tr-error")


def wait_button(page, i, text):
    page.wait_for_function(
        "([sel, text]) => document.querySelector(sel).textContent === text",
        arg=[f"{row(i)} .tr-btn", text],
    )


def audio_untouched(page):
    return page.evaluate(
        "(() => { const a = document.querySelector('audio');"
        " return a.paused && a.currentTime === 0 && a.played.length === 0; })()"
    )


# 1. 翻譯 shows the translation, becomes 重新翻譯, and does not start playback
def test_translate_shows_translation_without_playing(player, upstream):
    assert button_text(player, 2) == "翻譯"
    assert translation(player, 2) == ""
    player.click(f"{row(2)} .tr-btn")
    wait_button(player, 2, "重新翻譯")
    assert translation(player, 2) == "譯文一"
    assert error_text(player, 2) == ""
    assert len(upstream.requests) == 1
    # other rows untouched
    assert button_text(player, 3) == "翻譯"
    # clicking the buttons / translation text did not start (or stop) playback
    player.click(f"{row(2)} .tr-text")
    player.wait_for_timeout(300)
    assert audio_untouched(player)
    assert player.get_attribute("#btn-play", "data-state") == "paused"


# the translation controls must not start playback even while the audio is playing
def test_translation_clicks_do_not_stop_playback(player, upstream):
    player.set_checked("input[name=mode][value=continuous]", True)
    player.click(f"{row(1)} .text")
    player.wait_for_function("document.querySelector('audio').currentTime > 0.6")
    player.click(f"{row(5)} .tr-btn")
    wait_button(player, 5, "重新翻譯")
    player.click(f"{row(5)} .tr-text")
    assert player.get_attribute("#btn-play", "data-state") == "playing"
    assert player.evaluate("document.querySelector('audio').paused") is False
    assert player.evaluate("document.getElementById('sentence-list').dataset.current") != "5"
    player.click("#btn-play")


# in-flight state: button disabled and shows 翻譯中…
def test_button_disabled_while_in_flight(player, upstream):
    upstream.gate = threading.Event()
    player.click(f"{row(4)} .tr-btn")
    player.wait_for_function(
        "(sel) => { const b = document.querySelector(sel);"
        " return b.disabled && b.textContent === '翻譯中…'; }",
        arg=f"{row(4)} .tr-btn",
    )
    upstream.gate.set()
    wait_button(player, 4, "重新翻譯")
    assert player.is_enabled(f"{row(4)} .tr-btn")


# 2. reload keeps the translation
def test_translation_survives_reload(player):
    player.click(f"{row(2)} .tr-btn")
    wait_button(player, 2, "重新翻譯")
    player.reload()
    player.wait_for_selector(".row")
    assert translation(player, 2) == "譯文一"
    assert button_text(player, 2) == "重新翻譯"
    assert button_text(player, 3) == "翻譯"


# 3. context_n comes from the N input
def test_context_n_from_input(player, upstream, seeded):
    assert player.input_value("#context-n") == "3"  # default
    player.fill("#context-n", "1")
    with player.expect_request("**/translate") as info:
        player.click(f"{row(3)} .tr-btn")
    assert json.loads(info.value.post_data) == {"context_n": 1}
    wait_button(player, 3, "重新翻譯")
    assert upstream.user_message() == (
        f"PREVIOUS CONTEXT:\n{seeded[2].text}\n\nTARGET:\n{seeded[3].text}"
        f"\n\nFOLLOWING CONTEXT:\n{seeded[4].text}"
    )
    assert seeded[1].text not in upstream.user_message()
    # remembered in localStorage across a reload
    player.reload()
    player.wait_for_selector(".row")
    assert player.input_value("#context-n") == "1"


# the N input is clamped to an integer 0-10 (blank -> 3); shown, sent and reloaded values agree
def test_context_n_clamped_shown_sent_and_persisted(player, upstream):
    player.fill("#context-n", "99")
    player.press("#context-n", "Tab")  # blur -> change
    assert player.input_value("#context-n") == "10"
    with player.expect_request("**/translate") as info:
        player.click(f"{row(3)} .tr-btn")
    assert json.loads(info.value.post_data) == {"context_n": 10}
    wait_button(player, 3, "重新翻譯")
    player.reload()
    player.wait_for_selector(".row")
    assert player.input_value("#context-n") == "10"

    # blank -> default 3, also written back and remembered
    player.fill("#context-n", "")
    player.press("#context-n", "Tab")
    assert player.input_value("#context-n") == "3"
    player.reload()
    player.wait_for_selector(".row")
    assert player.input_value("#context-n") == "3"

    # no blur before clicking 翻譯: the sent value is still clamped, shown and persisted
    player.fill("#context-n", "-5")
    with player.expect_request("**/translate") as info:
        player.click(f"{row(4)} .tr-btn")
    assert json.loads(info.value.post_data) == {"context_n": 0}
    assert player.input_value("#context-n") == "0"
    wait_button(player, 4, "重新翻譯")
    player.reload()
    player.wait_for_selector(".row")
    assert player.input_value("#context-n") == "0"


def test_default_context_is_three(player, upstream, seeded):
    player.click(f"{row(4)} .tr-btn")
    wait_button(player, 4, "重新翻譯")
    previous = "\n".join(seeded[i].text for i in (1, 2, 3))
    following = "\n".join(s.text for s in seeded[5:8])
    assert upstream.user_message() == (
        f"PREVIOUS CONTEXT:\n{previous}\n\nTARGET:\n{seeded[4].text}"
        f"\n\nFOLLOWING CONTEXT:\n{following}"
    )


# 4. 429 -> message in the row, existing translation kept, button still usable
def test_quota_error_keeps_existing_translation(player, upstream):
    player.click(f"{row(2)} .tr-btn")
    wait_button(player, 2, "重新翻譯")
    upstream.status = 429
    player.click(f"{row(2)} .tr-btn")
    player.wait_for_function(
        "(sel) => document.querySelector(sel).textContent !== ''", arg=f"{row(2)} .tr-error"
    )
    assert error_text(player, 2) == "已達額度上限，稍後再試"
    assert translation(player, 2) == "譯文一"
    assert button_text(player, 2) == "重新翻譯"
    assert player.is_enabled(f"{row(2)} .tr-btn")
    color = player.evaluate(
        "(sel) => getComputedStyle(document.querySelector(sel)).color", f"{row(2)} .tr-error"
    )
    assert color == "rgb(180, 35, 24)"
    # a row without a translation shows the error and offers 翻譯 again
    player.click(f"{row(6)} .tr-btn")
    player.wait_for_function(
        "(sel) => document.querySelector(sel).textContent !== ''", arg=f"{row(6)} .tr-error"
    )
    assert error_text(player, 6) == "已達額度上限，稍後再試"
    assert button_text(player, 6) == "翻譯"
    assert translation(player, 6) == ""
    # recovery: the next try works and clears the error
    upstream.status = 200
    upstream.content = "恢復了"
    player.click(f"{row(6)} .tr-btn")
    wait_button(player, 6, "重新翻譯")
    assert translation(player, 6) == "恢復了"
    assert error_text(player, 6) == ""
    assert audio_untouched(player)


# 5. 重新翻譯 replaces the text
def test_retranslate_replaces_text(player, upstream):
    player.click(f"{row(2)} .tr-btn")
    wait_button(player, 2, "重新翻譯")
    assert translation(player, 2) == "譯文一"
    upstream.content = "譯文二"
    player.click(f"{row(2)} .tr-btn")
    player.wait_for_function(
        "(sel) => document.querySelector(sel).textContent === '譯文二'", arg=f"{row(2)} .tr-text"
    )
    assert button_text(player, 2) == "重新翻譯"
    player.reload()
    player.wait_for_selector(".row")
    assert translation(player, 2) == "譯文二"


# 6. no key configured -> message with a link to the settings page
def test_no_api_key_links_to_settings(server, new_page, upstream):
    page = new_page()
    page.goto(f"{server.url}/#/v/{PLAYER_VIDEO_ID}")
    page.wait_for_selector(".row")
    page.click(f"{row(2)} .tr-btn")
    page.wait_for_selector(f"{row(2)} .tr-error a")
    assert error_text(page, 2) == "請先到設定頁填入 API key"
    assert page.get_attribute(f"{row(2)} .tr-error a", "href") == "#/settings"
    assert page.is_enabled(f"{row(2)} .tr-btn")
    assert upstream.requests == []
    page.click(f"{row(2)} .tr-error a")
    page.wait_for_selector("#settings-form")
    assert page.evaluate("location.hash") == "#/settings"


# 7. settings page
def test_settings_page_saves_key_and_model(server, new_page):
    page = new_page()
    page.goto(f"{server.url}/#/settings")
    page.wait_for_selector("#key-status:not(:empty)")
    assert page.inner_text("#key-status") == "未設定"
    assert page.input_value("#api-key") == ""
    assert page.get_attribute("#api-key", "type") == "password"
    assert "（留空表示不變更）" in page.inner_text("#settings-form")
    default_model = page.input_value("#model")
    assert default_model

    page.fill("#api-key", KEY)
    page.click("#save-btn")
    page.wait_for_function("document.getElementById('key-status').textContent === '已設定'")
    assert page.inner_text("#save-status") == "已儲存"
    assert page.input_value("#api-key") == ""
    assert KEY not in page.content()
    assert page.input_value("#model") == default_model  # model unchanged

    page.fill("#model", "my-model-x")
    page.click("#save-btn")  # empty key field: the key stays
    page.wait_for_function("document.getElementById('save-status').textContent === '已儲存'")
    assert page.inner_text("#key-status") == "已設定"
    page.reload()
    page.wait_for_selector("#key-status:not(:empty)")
    assert page.input_value("#model") == "my-model-x"
    assert page.inner_text("#key-status") == "已設定"
    assert page.input_value("#api-key") == ""
    assert KEY not in page.content()
    assert KEY not in page.evaluate("document.documentElement.outerHTML")
    # back link returns home
    page.click("a.back")
    page.wait_for_selector("#history")


SETTINGS_CONTROLS = ("#save-btn", "#api-key", "#model", "#translation-prompt", "#reset-prompt")


# controls stay disabled until the initial GET /api/settings settles
def test_settings_controls_disabled_until_initial_load(server, new_page):
    page = new_page()
    held = []

    def handler(route):
        if route.request.method == "GET":
            held.append(route)  # hold the initial load
        else:
            route.continue_()

    page.route("**/api/settings", handler)
    page.goto(f"{server.url}/#/settings")
    page.wait_for_selector("#settings-form")
    deadline = time.time() + 10
    while not held and time.time() < deadline:
        page.wait_for_timeout(20)
    assert held, "initial GET /api/settings was not issued"
    for sel in SETTINGS_CONTROLS:
        assert page.is_disabled(sel), sel
    held[0].continue_()
    page.wait_for_selector("#key-status:not(:empty)")
    for sel in SETTINGS_CONTROLS:
        assert page.is_enabled(sel), sel


def test_settings_controls_enabled_after_failed_initial_load(server, new_page):
    page = new_page()
    page.route("**/api/settings", lambda route: route.abort())
    page.goto(f"{server.url}/#/settings")
    page.wait_for_function("document.getElementById('save-status').textContent === '無法載入設定'")
    for sel in ("#save-btn", "#api-key", "#model"):
        assert page.is_enabled(sel), sel
    # the prompt was never loaded, so it can be neither edited nor reset
    for sel in ("#translation-prompt", "#reset-prompt"):
        assert page.is_disabled(sel), sel


# a failed initial load must not let 儲存 wipe a stored custom prompt
def test_failed_initial_load_save_keeps_custom_prompt(server, new_page):
    url = f"{server.url}/api/settings"
    page = new_page()
    assert page.request.put(url, data={"translation_prompt": "自訂提示詞", "model": "m-old"}).ok
    page.route(
        "**/api/settings",
        lambda route: route.abort() if route.request.method == "GET" else route.continue_(),
    )
    page.goto(f"{server.url}/#/settings")
    page.wait_for_function("document.getElementById('save-status').textContent === '無法載入設定'")
    assert page.is_disabled("#translation-prompt")
    page.fill("#model", "m-new")
    page.click("#save-btn")
    page.wait_for_function("document.getElementById('save-status').textContent === '已儲存'")
    saved = page.request.get(url).json()
    assert saved["translation_prompt"] == "自訂提示詞"
    assert saved["model"] == "m-new"
    # the successful PUT delivered the prompt, so the prompt controls are usable now
    assert page.input_value("#translation-prompt") == "自訂提示詞"
    assert page.is_enabled("#translation-prompt")
    assert page.is_enabled("#reset-prompt")


# key + model saved through the settings UI are what the upstream receives
def test_settings_ui_key_and_model_reach_upstream(server, new_page, upstream):
    page = new_page()
    page.goto(f"{server.url}/#/settings")
    page.wait_for_selector("#key-status:not(:empty)")
    page.wait_for_selector("#save-btn:not([disabled])")
    page.fill("#api-key", KEY)
    page.fill("#model", "ui-model-7")
    page.click("#save-btn")
    page.wait_for_function("document.getElementById('save-status').textContent === '已儲存'")
    page.goto(f"{server.url}/#/v/{PLAYER_VIDEO_ID}")
    page.wait_for_selector(".row")
    page.click(f"{row(2)} .tr-btn")
    wait_button(page, 2, "重新翻譯")
    assert upstream.auth == [f"Bearer {KEY}"]
    assert upstream.models == ["ui-model-7"]


def test_home_has_settings_link(server, new_page):
    page = new_page()
    page.goto(f"{server.url}/")
    page.wait_for_selector("#history")
    assert page.inner_text("#settings-link") == "設定"
    page.click("#settings-link")
    page.wait_for_selector("#settings-form")
    assert page.evaluate("location.hash") == "#/settings"


# T-PE2 (a): first open shows the default prompt
def test_settings_shows_default_prompt(server, new_page):
    page = new_page()
    default = page.request.get(f"{server.url}/api/settings").json()["default_translation_prompt"]
    assert default
    page.goto(f"{server.url}/#/settings")
    page.wait_for_selector("#key-status:not(:empty)")
    assert page.input_value("#translation-prompt") == default
    assert page.inner_text("label[for=translation-prompt]") == "翻譯提示詞"
    assert "（只影響之後的翻譯；已翻好的句子請按「重新翻譯」）" in page.inner_text("#settings-form")
    assert page.inner_text("#reset-prompt") == "恢復預設"
    assert page.get_attribute("#reset-prompt", "type") == "button"


# T-PE2 (b): saved custom prompt persists and is the system message of a translation
def test_custom_prompt_saved_and_used(keyed_server, new_page, upstream):
    custom = "你是翻譯員。\n只輸出譯文，請用台灣用語。"
    page = new_page()
    page.goto(f"{keyed_server.url}/#/settings")
    page.wait_for_selector("#key-status:not(:empty)")
    page.wait_for_selector("#save-btn:not([disabled])")
    page.fill("#translation-prompt", custom)
    page.click("#save-btn")
    page.wait_for_function("document.getElementById('save-status').textContent === '已儲存'")
    page.reload()
    page.wait_for_selector("#key-status:not(:empty)")
    assert page.input_value("#translation-prompt") == custom
    page.goto(f"{keyed_server.url}/#/v/{PLAYER_VIDEO_ID}")
    page.wait_for_selector(".row")
    page.click(f"{row(2)} .tr-btn")
    wait_button(page, 2, "重新翻譯")
    assert upstream.system_message() == custom


# T-PE2 (c): 恢復預設 only fills the textbox; 儲存 makes it effective
def test_reset_prompt_fills_default_then_save_applies(keyed_server, new_page, upstream):
    url = f"{keyed_server.url}/api/settings"
    page = new_page()
    default = page.request.get(url).json()["default_translation_prompt"]
    assert page.request.put(url, data={"translation_prompt": "自訂提示詞"}).ok
    page.goto(f"{keyed_server.url}/#/settings")
    page.wait_for_selector("#key-status:not(:empty)")
    page.wait_for_selector("#save-btn:not([disabled])")
    assert page.input_value("#translation-prompt") == "自訂提示詞"

    sent = []
    page.on("request", lambda r: sent.append(r.url))
    page.click("#reset-prompt")
    assert page.input_value("#translation-prompt") == default
    assert page.inner_text("#save-status") == "已填入預設，按儲存後生效"
    page.wait_for_timeout(300)
    assert sent == []  # no request from 恢復預設
    assert page.request.get(url).json()["translation_prompt"] == "自訂提示詞"

    page.click("#save-btn")
    page.wait_for_function("document.getElementById('save-status').textContent === '已儲存'")
    assert page.request.get(url).json()["translation_prompt"] == default
    assert page.input_value("#translation-prompt") == default
    page.goto(f"{keyed_server.url}/#/v/{PLAYER_VIDEO_ID}")
    page.wait_for_selector(".row")
    page.click(f"{row(2)} .tr-btn")
    wait_button(page, 2, "重新翻譯")
    assert upstream.system_message() == default


# T-PE2 (e): the context label explains N
def test_context_label_mentions_both_sides(player):
    text = player.inner_text("label.context")
    assert "前後各 N 句" in text
    assert text.startswith("上下文句數 N（前後各 N 句）：")
