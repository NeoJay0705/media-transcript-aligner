"""T-E1 (home): submit, progress after reload, cache list, delete, retry."""

from datetime import UTC, datetime

import pytest

from tests.e2e.helpers import seed_video

pytestmark = pytest.mark.e2e

READY_ID = "READY_aaaaa"  # 11 chars
FAILED_ID = "FAILED_aaaa"
BUSY_ID = "BUSY_aaaaaa"
URL_BAD = "https://example.com/not-youtube"


def row(page, video_id):
    return page.locator(f'#history tbody tr[data-id="{video_id}"]')


def test_submit_already_ready_url_opens_player(data_dir, audio_fixture, start_server, new_page):
    audio, duration = audio_fixture
    seed_video(data_dir, READY_ID, title="Done talk", duration=duration, audio=audio)
    server = start_server()
    page = new_page()
    page.goto(server.url)
    page.fill("#url-input", f"https://youtu.be/{READY_ID}")
    page.click("#submit-btn")
    page.wait_for_function(f"location.hash === '#/v/{READY_ID}'")
    page.wait_for_selector(".player-bar")
    assert page.inner_text(".player-title .title") == "Done talk"
    assert page.evaluate("document.querySelector('audio').controls") is False


def test_invalid_url_shows_server_message(start_server, new_page):
    server = start_server()
    page = new_page()
    page.goto(server.url)
    page.fill("#url-input", URL_BAD)
    page.click("#submit-btn")
    page.wait_for_function("document.getElementById('message').textContent !== ''")
    assert page.inner_text("#message") == "不是有效的 YouTube 網址"
    assert page.locator("#history tbody tr").count() == 0


def test_progress_survives_reload_and_polling_stops(start_server, pipeline, new_page):
    pipeline.block(BUSY_ID)
    server = start_server()
    page = new_page()
    page.goto(server.url)
    page.fill("#url-input", f"https://www.youtube.com/watch?v={BUSY_ID}")
    page.click("#submit-btn")
    assert pipeline.reached[BUSY_ID].wait(10)
    status = row(page, BUSY_ID).locator(".status")
    status.wait_for()
    page.wait_for_function(
        "(id) => document.querySelector(`tr[data-id='${id}'] .status`)"
        "?.textContent === '處理中：辨識 45%'",
        arg=BUSY_ID,
    )
    # processing rows have neither delete nor retry
    assert row(page, BUSY_ID).locator("button").count() == 0
    assert row(page, BUSY_ID).locator(".title-text").inner_text() == f"Title {BUSY_ID}"

    page.reload()  # A2: progress is still visible
    page.wait_for_function(
        "(id) => document.querySelector(`tr[data-id='${id}'] .status`)"
        "?.textContent === '處理中：辨識 45%'",
        arg=BUSY_ID,
    )

    pipeline.release(BUSY_ID)
    page.wait_for_function(
        "(id) => document.querySelector(`tr[data-id='${id}'] .status`)?.textContent === '完成'",
        arg=BUSY_ID,
    )
    # nothing active any more: polling must have stopped
    list_requests = []
    page.on(
        "request", lambda r: list_requests.append(r.url) if r.url.endswith("/api/videos") else 0
    )
    page.wait_for_timeout(1600)
    assert list_requests == []


def test_queued_row_has_delete_and_polling_resumes_after_submit(start_server, pipeline, new_page):
    pipeline.block(BUSY_ID)
    server = start_server()
    page = new_page()
    page.goto(server.url)
    page.fill("#url-input", f"https://youtu.be/{BUSY_ID}")
    page.click("#submit-btn")
    assert pipeline.reached[BUSY_ID].wait(10)
    row(page, BUSY_ID).wait_for()
    page.fill("#url-input", f"https://youtu.be/{READY_ID}")
    page.click("#submit-btn")
    queued = row(page, READY_ID).locator(".status")
    queued.wait_for()
    assert queued.inner_text() == "排隊中"
    assert row(page, READY_ID).locator("button.delete").count() == 1
    assert row(page, READY_ID).locator("button.retry").count() == 0
    pipeline.release(BUSY_ID)
    page.wait_for_function(
        "(id) => document.querySelector(`tr[data-id='${id}'] .status`)?.textContent === '完成'",
        arg=READY_ID,
    )


def test_list_delete_and_retry(data_dir, audio_fixture, pipeline, start_server, new_page):
    audio, duration = audio_fixture
    opened = datetime(2026, 12, 5, 14, 20, tzinfo=UTC).timestamp()
    seed_video(
        data_dir,
        READY_ID,
        title="Talk ABC",
        duration=5400.0,
        last_opened_at=opened,
        audio=5 * 1024 * 1024,
    )
    seed_video(
        data_dir,
        FAILED_ID,
        status="failed",
        title=None,
        duration=None,
        error="下載失敗(fake)",
    )
    server = start_server()
    page = new_page()
    page.goto(server.url)
    ready, failed = row(page, READY_ID), row(page, FAILED_ID)
    ready.wait_for()
    assert ready.locator(".title-link").inner_text() == "Talk ABC"
    assert ready.locator(".title-link").get_attribute("href") == f"#/v/{READY_ID}"
    assert ready.locator(".duration").inner_text() == "1:30:00"
    assert ready.locator(".status").inner_text() == "完成"
    assert ready.locator(".size").inner_text() == "5.0 MB"
    assert ready.locator(".opened").inner_text() == "12/05 14:20"
    assert page.inner_text("#total-size") == "5.0 MB"

    # failed: shows the url (no title), the error, retry + delete; not clickable
    assert failed.locator(".title-text").inner_text().endswith(FAILED_ID)
    assert failed.locator(".title-link").count() == 0
    assert failed.locator(".duration").inner_text() == "-"
    assert failed.locator(".status").inner_text() == "失敗：下載失敗(fake)"
    assert failed.locator(".size").inner_text() == "-"
    assert failed.locator(".opened").inner_text() == "-"
    assert failed.locator("button.retry").count() == 1
    assert failed.locator("button.delete").count() == 1
    assert ready.locator("button.retry").count() == 0

    # retry requeues the url and it becomes ready
    failed.locator("button.retry").click()
    page.wait_for_function(
        "(id) => document.querySelector(`tr[data-id='${id}'] .status`)?.textContent === '完成'",
        arg=FAILED_ID,
    )
    assert failed.locator(".title-link").inner_text() == f"Title {FAILED_ID}"

    # delete (confirm dialog) removes the ready row and its size
    dialogs = []
    page.once("dialog", lambda d: (dialogs.append(d.message), d.accept()))
    ready.locator("button.delete").click()
    ready.wait_for(state="detached")
    assert dialogs and "Talk ABC" in dialogs[0]
    assert page.inner_text("#total-size") == "<0.1 MB"  # only the 4 KB retried video is left
    listed = page.evaluate("fetch('/api/videos').then((r) => r.json())")
    assert [v["id"] for v in listed["videos"]] == [FAILED_ID]


def test_delete_cancelled_keeps_row(data_dir, start_server, new_page):
    seed_video(data_dir, READY_ID, title="Keep me", audio=2048)
    server = start_server()
    page = new_page()
    page.goto(server.url)
    page.once("dialog", lambda d: d.dismiss())
    row(page, READY_ID).locator("button.delete").click()
    page.wait_for_timeout(300)
    assert row(page, READY_ID).count() == 1
