"""Mobile / home-screen checks: no horizontal overflow at 390 px, manifest and icons served."""

import json
import re
import struct
import urllib.request

import pytest

from tests.e2e.helpers import PLAYER_VIDEO_ID, player_sentences, seed_video

pytestmark = pytest.mark.e2e

IPHONE = {"width": 390, "height": 844}
LONG_TITLE = (
    "A very long talk title " + "that keeps going and going " * 6 + "Supercalifragilistic" * 3
)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
EXPECTED_SIZES = {
    "/static/icons/icon-180.png": 180,
    "/static/icons/icon-192.png": 192,
    "/static/icons/icon-512.png": 512,
}
WIDTHS_JS = "() => [document.documentElement.scrollWidth, window.innerWidth]"


@pytest.fixture
def mobile(data_dir, audio_fixture, start_server, new_page):
    audio, duration = audio_fixture
    seed_video(
        data_dir,
        PLAYER_VIDEO_ID,
        title=LONG_TITLE,
        duration=duration,
        sentences=player_sentences(duration),
        audio=audio,
        last_opened_at=1_700_000_000.0,
    )
    server = start_server()
    page = new_page(IPHONE)
    page.base = server.url
    return page


def assert_fits(page):
    scroll_width, inner_width = page.evaluate(WIDTHS_JS)
    assert scroll_width <= inner_width, f"{scroll_width} > {inner_width}"


def test_home_fits_390(mobile):
    mobile.goto(mobile.base)
    mobile.wait_for_selector("#history tbody tr")
    assert_fits(mobile)
    assert not mobile.locator("#history td.size").first.is_visible()
    assert not mobile.locator("#history td.opened").first.is_visible()
    assert mobile.locator("#history th:visible").count() == 4  # 標題 長度 狀態 + actions


def test_player_fits_390(mobile):
    mobile.goto(f"{mobile.base}/#/v/{PLAYER_VIDEO_ID}")
    mobile.wait_for_selector(".row")
    assert_fits(mobile)
    assert mobile.locator("#btn-play").bounding_box()["height"] >= 40


def test_settings_fits_390(mobile):
    mobile.goto(f"{mobile.base}/#/settings")
    mobile.wait_for_selector("#settings-form")
    mobile.wait_for_selector("#key-status[data-set]")  # GET /api/settings applied
    mobile.wait_for_selector("#save-btn:not([disabled])")
    assert_fits(mobile)


def fetch(url):
    with urllib.request.urlopen(url) as res:
        return res.status, res.headers.get_content_type(), res.read()


def png_size(data):
    assert data[:8] == PNG_MAGIC
    assert data[12:16] == b"IHDR"
    return struct.unpack(">II", data[16:24])


def test_manifest_and_icons(start_server):
    base = start_server().url
    status, _, body = fetch(f"{base}/static/manifest.webmanifest")
    assert status == 200
    manifest = json.loads(body)
    assert manifest["display"] == "standalone"
    urls = {icon["src"]: icon["sizes"] for icon in manifest["icons"]}
    assert urls
    for src, sizes in urls.items():
        assert EXPECTED_SIZES[src] == int(sizes.split("x")[0])
    for src, side in EXPECTED_SIZES.items():
        status, ctype, data = fetch(base + src)
        assert status == 200
        assert ctype == "image/png"
        assert png_size(data) == (side, side)


def test_index_links_manifest_and_icon(start_server):
    _, _, html = fetch(start_server().url + "/")
    html = html.decode()
    links = {}
    for tag in re.findall(r"<link\b[^>]*>", html):
        rel = re.search(r'rel="([^"]*)"', tag)
        href = re.search(r'href="([^"]*)"', tag)
        if rel and href:
            links[rel.group(1)] = href.group(1)
    assert links.get("manifest") == "/static/manifest.webmanifest"
    assert links.get("apple-touch-icon") == "/static/icons/icon-180.png"
