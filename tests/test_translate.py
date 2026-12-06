"""T-T1: settings + translation endpoint with a fake upstream (no network, no real API key)."""

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config, db, storage
from app.main import create_app
from app.translate import DEFAULT_PROMPT

VID = "vid00000001"
KEY = "test-key-123"
SENTENCES = [f"Sentence number {i}." for i in range(6)]


class FakeUpstream:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.status = 200
        self.body: object = None
        self.content = "你好"
        self.exc: Exception | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.exc is not None:
            raise self.exc
        if self.body is not None:
            if isinstance(self.body, str):
                return httpx.Response(self.status, text=self.body)
            return httpx.Response(self.status, json=self.body)
        return httpx.Response(
            self.status,
            json={"choices": [{"message": {"role": "assistant", "content": self.content}}]},
        )

    @property
    def last_json(self) -> dict:
        return json.loads(self.requests[-1].content)


def seed(data_dir, video_id, status, n=6, audio=True):
    conn = db.connect(data_dir)
    try:
        db.init_schema(conn)
        conn.execute(
            "INSERT INTO videos(id, url, title, duration, status, progress, queued_at) "
            "VALUES (?, ?, 'T', 10.0, ?, 100, ?)",
            (video_id, f"https://www.youtube.com/watch?v={video_id}", status, time.time()),
        )
        for i in range(n):
            conn.execute(
                "INSERT INTO sentences(video_id, idx, start, end, clip_start, clip_end, text) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (video_id, i, i + 1.0, i + 1.5, i + 0.5, i + 1.7, SENTENCES[i]),
            )
    finally:
        conn.close()
    d = storage.video_dir(data_dir, video_id)
    d.mkdir(parents=True, exist_ok=True)
    if audio:
        (d / "audio.m4a").write_bytes(b"a" * 100)


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / "data"


@pytest.fixture
def upstream():
    return FakeUpstream()


@pytest.fixture
def client(data_dir, upstream):
    seed(data_dir, VID, "ready")
    seed(data_dir, "vid00000002", "failed", audio=False)
    app = create_app(
        data_dir,
        lambda *a, **k: None,
        llm_transport=httpx.MockTransport(upstream),
        gemini_base_url="http://fake.invalid/v1beta/openai",
    )
    with TestClient(app) as c:
        yield c


@pytest.fixture
def keyed(client):
    assert client.put("/api/settings", json={"api_key": KEY, "model": "m1"}).status_code == 200
    return client


def tr(client, idx, video_id=VID, **body):
    return client.post(f"/api/videos/{video_id}/sentences/{idx}/translate", json=body)


def translations(client):
    sents = client.get(f"/api/videos/{VID}").json()["sentences"]
    return {s["idx"]: s["translation"] for s in sents}


# -- prompt ------------------------------------------------------------------


def user_msg(upstream) -> str:
    msgs = upstream.last_json["messages"]
    assert [m["role"] for m in msgs] == ["system", "user"]
    return msgs[1]["content"]


def fmt(previous: list[str], target: str, following: list[str]) -> str:
    prev = "\n".join(previous) or "(none)"
    foll = "\n".join(following) or "(none)"
    return f"PREVIOUS CONTEXT:\n{prev}\n\nTARGET:\n{target}\n\nFOLLOWING CONTEXT:\n{foll}"


def test_prompt_context_window(keyed, upstream):
    # middle sentence, N=2: exactly 2 before and 2 after, nothing else
    assert tr(keyed, 2, context_n=2).status_code == 200
    assert user_msg(upstream) == fmt(SENTENCES[0:2], SENTENCES[2], SENTENCES[3:5])
    assert SENTENCES[5] not in user_msg(upstream)
    assert tr(keyed, 3, context_n=2).status_code == 200
    assert user_msg(upstream) == fmt(SENTENCES[1:3], SENTENCES[3], SENTENCES[4:6])
    assert SENTENCES[0] not in user_msg(upstream)


def test_prompt_previous_clamped_at_start(keyed, upstream):
    assert tr(keyed, 1, context_n=3).status_code == 200
    assert user_msg(upstream) == fmt(SENTENCES[0:1], SENTENCES[1], SENTENCES[2:5])
    assert tr(keyed, 0).status_code == 200
    assert user_msg(upstream) == fmt([], SENTENCES[0], SENTENCES[1:4])
    assert user_msg(upstream).startswith("PREVIOUS CONTEXT:\n(none)\n\nTARGET:\n")


def test_prompt_following_clamped_at_end(keyed, upstream):
    assert tr(keyed, 4, context_n=3).status_code == 200
    assert user_msg(upstream) == fmt(SENTENCES[1:4], SENTENCES[4], SENTENCES[5:6])
    assert tr(keyed, 5, context_n=3).status_code == 200
    assert user_msg(upstream) == fmt(SENTENCES[2:5], SENTENCES[5], [])
    assert user_msg(upstream).endswith("\n\nFOLLOWING CONTEXT:\n(none)")


def test_default_context_is_3_and_zero_allowed(keyed, upstream):
    assert keyed.post(f"/api/videos/{VID}/sentences/1/translate").status_code == 200
    assert user_msg(upstream) == fmt(SENTENCES[0:1], SENTENCES[1], SENTENCES[2:5])
    assert keyed.post(f"/api/videos/{VID}/sentences/2/translate").status_code == 200
    assert user_msg(upstream) == fmt(SENTENCES[0:2], SENTENCES[2], SENTENCES[3:6])
    # N=0: both contexts are (none)
    assert tr(keyed, 3, context_n=0).status_code == 200
    assert user_msg(upstream) == (
        f"PREVIOUS CONTEXT:\n(none)\n\nTARGET:\n{SENTENCES[3]}\n\nFOLLOWING CONTEXT:\n(none)"
    )


def test_default_system_prompt(keyed, upstream):
    assert tr(keyed, 2).status_code == 200
    assert upstream.last_json["messages"][0] == {"role": "system", "content": DEFAULT_PROMPT}


def test_custom_prompt_used_and_reported(keyed, upstream):
    r = keyed.put("/api/settings", json={"translation_prompt": "custom X"})
    assert r.status_code == 200
    got = keyed.get("/api/settings").json()
    assert got["translation_prompt"] == "custom X"
    assert got["default_translation_prompt"] == DEFAULT_PROMPT
    assert tr(keyed, 2).status_code == 200
    assert upstream.last_json["messages"][0] == {"role": "system", "content": "custom X"}


@pytest.mark.parametrize("restore", ["", "   ", DEFAULT_PROMPT, f"  {DEFAULT_PROMPT}\n"])
def test_prompt_restore_default(keyed, upstream, data_dir, restore):
    keyed.put("/api/settings", json={"translation_prompt": "custom X"})
    saved = json.loads((data_dir / "settings.json").read_text())
    assert saved["translation_prompt"] == "custom X"
    assert keyed.put("/api/settings", json={"translation_prompt": restore}).status_code == 200
    got = keyed.get("/api/settings").json()
    assert got["translation_prompt"] == DEFAULT_PROMPT
    assert got["default_translation_prompt"] == DEFAULT_PROMPT
    saved = json.loads((data_dir / "settings.json").read_text())
    assert saved["translation_prompt"] is None
    assert tr(keyed, 2).status_code == 200
    assert upstream.last_json["messages"][0]["content"] == DEFAULT_PROMPT


def test_key_model_update_keeps_custom_prompt(keyed, data_dir):
    keyed.put("/api/settings", json={"translation_prompt": "  custom X \n"})
    assert keyed.put("/api/settings", json={"api_key": "k2", "model": "m9"}).status_code == 200
    got = keyed.get("/api/settings").json()
    assert (got["model"], got["translation_prompt"]) == ("m9", "custom X")
    saved = json.loads((data_dir / "settings.json").read_text())
    assert saved == {"api_key": "k2", "model": "m9", "translation_prompt": "custom X"}


def test_settings_never_return_key(keyed):
    keyed.put("/api/settings", json={"translation_prompt": "custom X"})
    for r in (keyed.get("/api/settings"), keyed.put("/api/settings", json={})):
        assert KEY not in r.text
        assert "api_key" not in r.json()
        assert set(r.json()) == {
            "model",
            "api_key_set",
            "translation_prompt",
            "default_translation_prompt",
        }


def test_request_shape(keyed, upstream):
    assert tr(keyed, 2).status_code == 200
    req = upstream.requests[-1]
    assert req.method == "POST"
    assert str(req.url) == "http://fake.invalid/v1beta/openai/chat/completions"
    assert req.headers["Authorization"] == f"Bearer {KEY}"
    assert upstream.last_json["model"] == "m1"


# -- success -------------------------------------------------------------------


def test_success_stores_and_overwrites(keyed, upstream):
    upstream.content = "  第一版  \n"
    r = tr(keyed, 2)
    assert r.status_code == 200
    assert r.json() == {"idx": 2, "translation": "第一版"}
    assert translations(keyed) == {0: None, 1: None, 2: "第一版", 3: None, 4: None, 5: None}
    upstream.content = "第二版"
    assert tr(keyed, 2).json()["translation"] == "第二版"
    assert translations(keyed)[2] == "第二版"


# -- errors --------------------------------------------------------------------

ERRORS = [
    pytest.param(dict(status=429, body="rate"), 429, "quota_exceeded", id="429"),
    pytest.param(
        dict(status=400, body='{"error":{"details":[{"reason":"API_KEY_INVALID"}]}}'),
        400,
        "invalid_api_key",
        id="400-key-invalid",
    ),
    pytest.param(
        dict(status=400, body="API key not valid. Please pass a valid API key."),
        400,
        "invalid_api_key",
        id="400-key-not-valid",
    ),
    pytest.param(dict(status=401, body="no"), 400, "invalid_api_key", id="401"),
    pytest.param(dict(status=403, body="no"), 400, "invalid_api_key", id="403"),
    pytest.param(dict(status=400, body="bad request"), 502, "llm_error", id="400-other"),
    pytest.param(dict(status=500, body="boom"), 502, "llm_error", id="500"),
    pytest.param(dict(exc=httpx.ReadTimeout("slow")), 504, "llm_timeout", id="timeout"),
    pytest.param(dict(exc=httpx.ConnectTimeout("slow")), 504, "llm_timeout", id="connect-timeout"),
    pytest.param(dict(exc=httpx.ConnectError("down")), 502, "llm_error", id="network"),
    pytest.param(dict(content=""), 502, "llm_error", id="empty"),
    pytest.param(dict(content="   \n"), 502, "llm_error", id="blank"),
    pytest.param(dict(body="not json"), 502, "llm_error", id="malformed"),
    pytest.param(dict(body={"choices": []}), 502, "llm_error", id="no-choices"),
]


@pytest.mark.parametrize(("setup", "status", "code"), ERRORS)
def test_upstream_errors_store_nothing(keyed, upstream, setup, status, code):
    # a previously stored translation must survive the failure
    upstream.content = "舊譯文"
    assert tr(keyed, 3).status_code == 200
    for k, v in setup.items():
        setattr(upstream, k, v)
    r = tr(keyed, 3)
    assert (r.status_code, r.json()["error"]) == (status, code)
    assert KEY not in r.text
    r2 = tr(keyed, 1)  # a sentence with no prior translation
    assert r2.status_code == status
    assert translations(keyed) == {0: None, 1: None, 2: None, 3: "舊譯文", 4: None, 5: None}


def test_error_messages(keyed, upstream):
    upstream.status = 429
    assert tr(keyed, 0).json()["message"] == "已達額度上限，稍後再試"
    upstream.status = 401
    assert tr(keyed, 0).json()["message"] == "API key 無效"
    upstream.status = 500
    assert tr(keyed, 0).json()["message"] == "翻譯失敗，請重試"
    upstream.status = 200
    upstream.exc = httpx.ReadTimeout("slow")
    assert tr(keyed, 0).json()["message"] == "翻譯逾時，請重試或改用較快的模型"


@pytest.mark.parametrize("bad_key", ["金鑰-key", "ab\u200bcd", "a\nb"])
def test_non_ascii_printable_key_is_invalid_without_network(client, upstream, bad_key):
    assert client.put("/api/settings", json={"api_key": bad_key}).status_code == 200
    r = tr(client, 0)
    assert (r.status_code, r.json()["error"]) == (400, "invalid_api_key")
    assert r.json()["message"] == "API key 無效"
    assert upstream.requests == []
    assert bad_key not in r.text
    assert translations(client)[0] is None


def test_no_key(client, upstream):
    r = tr(client, 0)
    assert r.status_code == 400
    assert r.json() == {"error": "no_api_key", "message": "請先到設定頁填入 API key"}
    assert upstream.requests == []


# -- settings --------------------------------------------------------------------


def settings_view(model: str, key_set: bool) -> dict:
    return {
        "model": model,
        "api_key_set": key_set,
        "translation_prompt": DEFAULT_PROMPT,
        "default_translation_prompt": DEFAULT_PROMPT,
    }


def test_settings_flow(client, data_dir):
    r = client.get("/api/settings")
    assert r.json() == settings_view("gemini-3.5-flash-lite", False)
    assert config.DEFAULT_MODEL == "gemini-3.5-flash-lite"
    assert not (data_dir / "settings.json").exists()

    r = client.put("/api/settings", json={"api_key": KEY, "model": "m1"})
    assert r.status_code == 200
    assert r.json() == settings_view("m1", True)
    assert KEY not in r.text
    r = client.get("/api/settings")
    assert r.json() == settings_view("m1", True)
    assert KEY not in r.text
    assert (data_dir / "settings.json").is_file()
    assert (data_dir / "settings.json").stat().st_mode & 0o777 == 0o600

    # empty / absent fields leave values unchanged
    assert client.put("/api/settings", json={"api_key": ""}).json()["api_key_set"] is True
    assert client.put("/api/settings", json={"model": "  "}).json()["model"] == "m1"
    assert client.put("/api/settings", json={}).json() == settings_view("m1", True)
    assert client.put("/api/settings", json={"model": " m2 "}).json()["model"] == "m2"
    saved = json.loads((data_dir / "settings.json").read_text())
    assert saved == {"api_key": KEY, "model": "m2", "translation_prompt": None}
    assert [p.name for p in data_dir.iterdir() if p.name.endswith(".tmp")] == []


# -- validation ------------------------------------------------------------------


@pytest.mark.parametrize("n", [11, -1, "x"])
def test_bad_context_n(keyed, upstream, n):
    r = tr(keyed, 2, context_n=n)
    assert (r.status_code, r.json()["error"]) == (400, "invalid_request")
    assert upstream.requests == []


def test_bad_idx_type(keyed):
    r = keyed.post(f"/api/videos/{VID}/sentences/abc/translate", json={})
    assert (r.status_code, r.json()["error"]) == (400, "invalid_request")


def test_invalid_unknown_not_ready_out_of_range(keyed, upstream):
    r = tr(keyed, 0, video_id="bad")
    assert (r.status_code, r.json()["error"]) == (400, "invalid_id")
    r = tr(keyed, 0, video_id="nope0000000")
    assert (r.status_code, r.json()["error"]) == (404, "not_found")
    r = tr(keyed, 0, video_id="vid00000002")
    assert (r.status_code, r.json()) == (409, {"error": "not_ready", "message": "影片尚未處理完成"})
    for idx in (6, -1, 99):
        r = tr(keyed, idx)
        assert (r.status_code, r.json()["error"]) == (404, "not_found")
    assert upstream.requests == []


def test_existing_routes_still_work(keyed):
    assert keyed.get(f"/api/videos/{VID}").status_code == 200
    assert keyed.delete(f"/api/videos/{VID}").status_code == 204
    assert keyed.get(f"/api/videos/{VID}").status_code == 404
