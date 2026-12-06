import shutil
import subprocess

import pytest
from playwright.sync_api import sync_playwright

pytestmark = pytest.mark.e2e


def test_chromium_plays_aac_m4a(tmp_path):
    assert shutil.which("ffmpeg"), "ffmpeg required"
    audio = tmp_path / "tone.m4a"
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
            "-c:a", "aac", str(audio),
        ],
        check=True,
    )  # fmt: skip
    page_file = tmp_path / "page.html"
    page_file.write_text(
        "<script>window.__err = null;</script>"
        f'<audio id="a" src="{audio.as_uri()}" '
        'onerror="window.__err = this.error ? this.error.code : -1"></audio>'
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        try:
            page = browser.new_page()
            page.goto(page_file.as_uri())
            page.evaluate("document.getElementById('a').play()")
            page.wait_for_function("document.getElementById('a').currentTime > 1.0", timeout=10000)
            assert page.evaluate("window.__err") is None
            assert page.evaluate("document.getElementById('a').error") is None
        finally:
            browser.close()
