import pytest
from playwright.sync_api import sync_playwright

from tests.e2e.helpers import CHROMIUM_ARGS, ControlledPipeline, LiveServer, make_audio


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(args=CHROMIUM_ARGS)
        try:
            yield b
        finally:
            b.close()


@pytest.fixture(scope="session")
def audio_fixture(tmp_path_factory):
    """(path, duration) of a ~12 s AAC m4a."""
    path = tmp_path_factory.mktemp("audio") / "tone.m4a"
    return path, make_audio(path)


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / "data"


@pytest.fixture
def pipeline():
    p = ControlledPipeline()
    yield p
    p.release_all()


@pytest.fixture
def start_server(data_dir, pipeline):
    """Factory: seed the data dir first, then call start_server() to get a running LiveServer."""
    servers: list[LiveServer] = []

    def _start(**app_kwargs) -> LiveServer:
        server = LiveServer(data_dir, pipeline, **app_kwargs).start()
        servers.append(server)
        return server

    yield _start
    pipeline.release_all()
    for s in servers:
        s.stop()


@pytest.fixture
def new_page(browser):
    """Factory for pages in a fresh context (UTC time zone, small viewport by default)."""
    contexts = []

    def _new(viewport=None):
        ctx = browser.new_context(
            viewport=viewport or {"width": 900, "height": 700}, timezone_id="UTC", locale="zh-TW"
        )
        contexts.append(ctx)
        page = ctx.new_page()
        page.set_default_timeout(10000)
        return page

    yield _new
    for c in contexts:
        c.close()
