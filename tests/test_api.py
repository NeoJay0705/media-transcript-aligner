"""T-A1 + T-A2: API with a fake pipeline (no GPU, no network)."""

import fcntl
import os
import socket
import subprocess
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, storage
from app.main import create_app
from app.pipeline import PipelineError, PipelineResult
from app.sentences import Sentence

REPO_ROOT = Path(__file__).resolve().parent.parent
AUDIO_BYTES = 5000


def vid(n: int) -> str:
    return f"vid{n:08d}"  # 11 chars


def url(n: int) -> str:
    return f"https://youtu.be/{vid(n)}"


class FakePipeline:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.running = 0
        self.max_running = 0
        self.gates: dict[str, threading.Event] = {}
        self.started: dict[str, threading.Event] = defaultdict(threading.Event)
        self.fail_ids: set[str] = set()
        self._lock = threading.Lock()

    def block(self, video_id: str) -> None:
        self.gates[video_id] = threading.Event()

    def release(self, video_id: str) -> None:
        self.gates[video_id].set()

    def release_all(self) -> None:
        for g in self.gates.values():
            g.set()

    def __call__(self, video_id, dest_dir, on_stage, on_title=None):
        with self._lock:
            self.calls.append(video_id)
            self.running += 1
            self.max_running = max(self.max_running, self.running)
        try:
            on_stage("downloading", 0)
            if on_title:
                on_title(f"Title {video_id}")
            self.started[video_id].set()
            gate = self.gates.get(video_id)
            if gate is not None and not gate.wait(30):
                raise RuntimeError("test gate timeout")
            if video_id in self.fail_ids:
                (Path(dest_dir) / "partial.bin").write_bytes(b"\x02" * 100)
                raise PipelineError("fake failure")
            (Path(dest_dir) / "audio.m4a").write_bytes(b"\x01" * AUDIO_BYTES)
            on_stage("downloading", 100)
            on_stage("transcribing", 50)
            on_stage("segmenting", 100)
            sentences = [
                Sentence(
                    0,
                    1.0,
                    2.0,
                    0.5,
                    2.2,
                    "Hello world.",
                    words=(("Hello", 1.0, 1.23456), (" world.", 1.23456, 2.0)),
                ),
                Sentence(
                    1,
                    3.0,
                    4.0,
                    2.5,
                    4.2,
                    "Second one?",
                    words=((" Second", 3.0, 3.5), (" one?", 3.5, 4.0)),
                ),
                Sentence(2, 5.0, 6.0, 4.5, 6.2, "Third."),
            ]
            return PipelineResult(title=f"Title {video_id}", duration=10.0, sentences=sentences)
        finally:
            with self._lock:
                self.running -= 1


@pytest.fixture
def fake():
    return FakePipeline()


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / "data"


@pytest.fixture
def client(data_dir, fake):
    with TestClient(create_app(data_dir, fake)) as c:
        yield c
        fake.release_all()


def wait_status(client, video_id, status, timeout=15):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = client.get("/api/videos")
        last = next((v for v in r.json()["videos"] if v["id"] == video_id), None)
        if last and last["status"] == status:
            return last
        time.sleep(0.02)
    raise AssertionError(f"{video_id} never reached {status}; last={last}")


def wait_started(fake, video_id, timeout=15):
    assert fake.started[video_id].wait(timeout), f"{video_id} never started"


def count(data_dir, table, video_id):
    conn = db.connect(data_dir)
    try:
        return conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {'id' if table == 'videos' else 'video_id'}=?",
            (video_id,),
        ).fetchone()[0]
    finally:
        conn.close()


def seed_video(data_dir, video_id, status, *, audio=False, sentences=0, error=None):
    conn = db.connect(data_dir)
    try:
        db.init_schema(conn)
        conn.execute(
            "INSERT INTO videos(id, url, title, duration, status, progress, error, queued_at) "
            "VALUES (?, ?, 'T', 10.0, ?, 50, ?, ?)",
            (video_id, f"https://www.youtube.com/watch?v={video_id}", status, error, time.time()),
        )
        for i in range(sentences):
            conn.execute(
                "INSERT INTO sentences(video_id, idx, start, end, clip_start, clip_end, text) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (video_id, i, i + 1.0, i + 1.5, i + 0.5, i + 1.7, f"s{i}"),
            )
    finally:
        conn.close()
    d = storage.video_dir(data_dir, video_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / "partial.bin").write_bytes(b"x" * 10)
    if audio:
        (d / "audio.m4a").write_bytes(b"a" * 2000)


# 1
def test_new_url_becomes_ready(client, data_dir, fake):
    r = client.post("/api/videos", json={"url": url(1)})
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == vid(1)
    assert body["url"] == f"https://www.youtube.com/watch?v={vid(1)}"
    assert body["status"] in ("queued", "downloading", "transcribing", "segmenting", "ready")
    listed = wait_status(client, vid(1), "ready")
    assert listed["last_opened_at"] is None
    assert listed["progress"] == 100
    assert listed["size_bytes"] == AUDIO_BYTES

    d = client.get(f"/api/videos/{vid(1)}").json()
    assert d["status"] == "ready"
    assert d["title"] == f"Title {vid(1)}"
    assert d["duration"] == 10.0
    assert [s["idx"] for s in d["sentences"]] == [0, 1, 2]
    assert d["sentences"][0] == {
        "idx": 0,
        "start": 1.0,
        "end": 2.0,
        "clip_start": 0.5,
        "clip_end": 2.2,
        "text": "Hello world.",
        "words": [["Hello", 1.0, 1.235], [" world.", 1.235, 2.0]],
        "translation": None,
    }
    assert d["sentences"][1]["words"] == [[" Second", 3.0, 3.5], [" one?", 3.5, 4.0]]
    assert d["sentences"][2]["words"] is None  # empty words are stored as NULL
    assert d["last_opened_at"] is not None
    listed = client.get("/api/videos").json()
    assert listed["videos"][0]["last_opened_at"] == d["last_opened_at"]
    assert listed["total_size_bytes"] == AUDIO_BYTES


# 2
def test_same_url_when_ready_returns_existing(client, fake):
    client.post("/api/videos", json={"url": url(1)})
    first = wait_status(client, vid(1), "ready")
    r = client.post("/api/videos", json={"url": f"https://www.youtube.com/watch?v={vid(1)}"})
    assert r.status_code == 200
    assert r.json() == first
    time.sleep(0.2)
    assert fake.calls == [vid(1)]


# 3
def test_same_url_while_processing(client, fake):
    fake.block(vid(1))
    client.post("/api/videos", json={"url": url(1)})
    wait_started(fake, vid(1))
    r = client.post("/api/videos", json={"url": url(1)})
    assert r.status_code == 200
    assert r.json()["status"] in ("downloading", "transcribing", "segmenting")
    assert r.json()["title"] == f"Title {vid(1)}"
    fake.release(vid(1))
    wait_status(client, vid(1), "ready")
    assert fake.calls == [vid(1)]


# 4
def test_failure_then_retry(client, data_dir, fake):
    fake.fail_ids.add(vid(1))
    client.post("/api/videos", json={"url": url(1)})
    failed = wait_status(client, vid(1), "failed")
    assert failed["error"] == "fake failure"
    assert failed["size_bytes"] == 0
    assert not storage.video_dir(data_dir, vid(1)).exists()  # partial file was removed

    fake.fail_ids.clear()
    fake.block(vid(1))
    fake.started[vid(1)].clear()
    r = client.post("/api/videos", json={"url": url(1)})
    assert r.status_code == 200
    assert r.json()["status"] in ("queued", "downloading")
    assert r.json()["error"] is None
    fake.release(vid(1))
    wait_status(client, vid(1), "ready")
    assert fake.calls == [vid(1), vid(1)]


def test_retried_failed_video_goes_to_back_of_queue(client, fake):
    fake.fail_ids.add(vid(3))
    client.post("/api/videos", json={"url": url(3)})
    wait_status(client, vid(3), "failed")
    fake.fail_ids.clear()

    fake.block(vid(1))
    client.post("/api/videos", json={"url": url(1)})
    wait_started(fake, vid(1))
    queued_b = client.post("/api/videos", json={"url": url(2)}).json()
    retried = client.post("/api/videos", json={"url": url(3)}).json()
    assert retried["status"] == "queued"
    assert retried["queued_at"] > queued_b["queued_at"]
    listed = [v["id"] for v in client.get("/api/videos").json()["videos"]]
    assert listed == [vid(1), vid(2), vid(3)]

    fake.release(vid(1))
    for n in (1, 2, 3):
        wait_status(client, vid(n), "ready")
    assert fake.calls == [vid(3), vid(1), vid(2), vid(3)]


def test_unexpected_exception_message(client, fake):
    def boom(*a, **k):
        raise KeyError("oops")

    client.app.state.worker.pipeline_fn = boom
    client.post("/api/videos", json={"url": url(1)})
    failed = wait_status(client, vid(1), "failed")
    assert failed["error"] == "處理失敗：KeyError: 'oops'"


# 5
def test_restart_recovery(data_dir, fake):
    seed_video(data_dir, vid(1), "transcribing")
    seed_video(data_dir, vid(2), "ready", audio=True, sentences=2)
    seed_video(data_dir, vid(3), "ready", sentences=1)
    seed_video(data_dir, vid(4), "queued")
    orphan = storage.video_dir(data_dir, vid(9))
    orphan.mkdir(parents=True)
    (orphan / "audio.m4a").write_bytes(b"o")

    fake.block(vid(4))  # keep the queued row observable
    with TestClient(create_app(data_dir, fake)) as c:
        videos = {v["id"]: v for v in c.get("/api/videos").json()["videos"]}
        assert videos[vid(1)]["status"] == "failed"
        assert videos[vid(1)]["error"] == "服務中斷"
        assert not storage.video_dir(data_dir, vid(1)).exists()

        assert videos[vid(2)]["status"] == "ready"
        assert videos[vid(2)]["error"] is None
        assert len(c.get(f"/api/videos/{vid(2)}").json()["sentences"]) == 2
        assert (storage.video_dir(data_dir, vid(2)) / "audio.m4a").is_file()

        assert videos[vid(3)]["status"] == "failed"
        assert videos[vid(3)]["error"] == "檔案遺失"

        wait_started(fake, vid(4))  # queued row was kept and is now processed
        assert not orphan.exists()
        fake.release_all()
        wait_status(c, vid(4), "ready")
    assert fake.calls == [vid(4)]


# 6
def test_delete_ready_removes_children(client, data_dir):
    client.post("/api/videos", json={"url": url(1)})
    wait_status(client, vid(1), "ready")
    conn = db.connect(data_dir)
    conn.execute("INSERT INTO translations VALUES (?, 0, '你好')", (vid(1),))
    conn.close()
    d = client.get(f"/api/videos/{vid(1)}").json()
    assert d["sentences"][0]["translation"] == "你好"
    assert d["sentences"][1]["translation"] is None

    r = client.delete(f"/api/videos/{vid(1)}")
    assert r.status_code == 204
    assert count(data_dir, "videos", vid(1)) == 0
    assert count(data_dir, "sentences", vid(1)) == 0
    assert count(data_dir, "translations", vid(1)) == 0
    assert not storage.video_dir(data_dir, vid(1)).exists()
    assert client.get(f"/api/videos/{vid(1)}").status_code == 404


# 7
def test_delete_queued_is_never_processed(client, fake):
    fake.block(vid(1))
    client.post("/api/videos", json={"url": url(1)})
    wait_started(fake, vid(1))
    r = client.post("/api/videos", json={"url": url(2)})
    assert r.json()["status"] == "queued"
    assert client.delete(f"/api/videos/{vid(2)}").status_code == 204
    fake.release(vid(1))
    wait_status(client, vid(1), "ready")
    time.sleep(0.3)
    assert fake.calls == [vid(1)]
    assert client.get(f"/api/videos/{vid(2)}").status_code == 404


# 8
def test_delete_while_processing_is_409(client, fake):
    fake.block(vid(1))
    client.post("/api/videos", json={"url": url(1)})
    wait_started(fake, vid(1))
    r = client.delete(f"/api/videos/{vid(1)}")
    assert r.status_code == 409
    assert r.json()["error"] == "processing"
    assert r.json()["message"] == "處理中無法刪除"
    fake.release(vid(1))
    wait_status(client, vid(1), "ready")


# 9
def test_queue_runs_in_order_one_at_a_time(client, fake):
    fake.block(vid(1))
    for n in (1, 2, 3):
        client.post("/api/videos", json={"url": url(n)})
        if n == 1:
            wait_started(fake, vid(1))
    listed = client.get("/api/videos").json()["videos"]
    assert [(v["id"], v["status"]) for v in listed][1:] == [(vid(2), "queued"), (vid(3), "queued")]
    assert listed[0]["id"] == vid(1)
    fake.release(vid(1))
    for n in (1, 2, 3):
        wait_status(client, vid(n), "ready")
    assert fake.calls == [vid(1), vid(2), vid(3)]
    assert fake.max_running == 1


# 10
def test_invalid_inputs(client):
    for bad in ("https://example.com/watch?v=aaaaaaaaaaa", "not a url", ""):
        r = client.post("/api/videos", json={"url": bad})
        assert r.status_code == 400, bad
        assert r.json()["error"] == "invalid_url"
        assert r.json()["message"] == "不是有效的 YouTube 網址"
    assert client.post("/api/videos", json={}).status_code == 400

    for bad_id in ("..%2F..", "short", "aaaaaaaaaaaa"):
        for r in (
            client.get(f"/api/videos/{bad_id}"),
            client.delete(f"/api/videos/{bad_id}"),
            client.get(f"/media/{bad_id}/audio.m4a"),
        ):
            assert r.status_code == 400, bad_id
            assert r.json()["error"] == "invalid_id"

    good = "zzzzzzzzzzz"
    for r in (
        client.get(f"/api/videos/{good}"),
        client.delete(f"/api/videos/{good}"),
        client.get(f"/media/{good}/audio.m4a"),
    ):
        assert r.status_code == 404
        assert r.json()["error"] == "not_found"


def test_validation_error_on_other_routes_is_generic(client):
    @client.app.get("/api/_probe")
    def probe(n: int) -> dict:
        return {"n": n}

    r = client.get("/api/_probe", params={"n": "x"})
    assert r.status_code == 400
    assert r.json() == {"error": "invalid_request", "message": "請求格式錯誤"}
    assert client.get("/api/_probe", params={"n": "3"}).json() == {"n": 3}


def test_list_order(client, data_dir, fake):
    for n in (1, 2, 3):
        client.post("/api/videos", json={"url": url(n)})
        wait_status(client, vid(n), "ready")
    client.get(f"/api/videos/{vid(2)}")
    time.sleep(0.01)
    client.get(f"/api/videos/{vid(1)}")  # most recently opened; vid(3) never opened
    fake.block(vid(4))
    fake.block(vid(5))
    client.post("/api/videos", json={"url": url(4)})
    wait_started(fake, vid(4))
    client.post("/api/videos", json={"url": url(5)})
    ids = [v["id"] for v in client.get("/api/videos").json()["videos"]]
    assert ids == [vid(4), vid(5), vid(1), vid(2), vid(3)]


# 11
def test_audio_range_request(client):
    client.post("/api/videos", json={"url": url(1)})
    wait_status(client, vid(1), "ready")
    r = client.get(f"/media/{vid(1)}/audio.m4a", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206
    assert len(r.content) == 100
    assert r.headers["content-range"] == f"bytes 0-99/{AUDIO_BYTES}"
    assert r.headers["content-type"] == "audio/mp4"
    full = client.get(f"/media/{vid(1)}/audio.m4a")
    assert full.status_code == 200
    assert len(full.content) == AUDIO_BYTES


def test_index_still_served(client):
    assert client.get("/").status_code == 200


# 12
def test_second_instance_exits_without_touching_state(data_dir):
    seed_video(data_dir, vid(1), "transcribing")
    fd = os.open(data_dir / ".lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "MTA_DATA_DIR": str(data_dir), "MTA_PORT": str(port)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "app"],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    bound = False
    deadline = time.time() + 30
    try:
        while proc.poll() is None and time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                bound = True
            except OSError:
                pass
            time.sleep(0.05)
        code = proc.poll()
        assert code is not None, "second instance did not exit within 30 s"
        output = proc.stdout.read()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        os.close(fd)
    assert code != 0, output
    assert not bound
    conn = db.connect(data_dir)
    try:
        row = conn.execute("SELECT status, error FROM videos WHERE id=?", (vid(1),)).fetchone()
    finally:
        conn.close()
    assert row["status"] == "transcribing"
    assert row["error"] is None
    assert storage.video_dir(data_dir, vid(1)).is_dir()


# ---- T-W2: words column ----

OLD_SCHEMA = """
CREATE TABLE videos (
    id TEXT PRIMARY KEY, url TEXT NOT NULL, title TEXT, duration REAL, status TEXT NOT NULL,
    progress REAL NOT NULL DEFAULT 0, error TEXT, queued_at REAL NOT NULL, last_opened_at REAL
);
CREATE TABLE sentences (
    video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL, start REAL, end REAL, clip_start REAL, clip_end REAL, text TEXT,
    PRIMARY KEY (video_id, idx)
);
CREATE TABLE translations (
    video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL, text TEXT NOT NULL, PRIMARY KEY (video_id, idx)
);
"""


def sentence_columns(data_dir):
    conn = db.connect(data_dir)
    try:
        return [r["name"] for r in conn.execute("PRAGMA table_info(sentences)")]
    finally:
        conn.close()


def test_words_returned_rounded_and_null_when_empty(client):
    client.post("/api/videos", json={"url": url(1)})
    wait_status(client, vid(1), "ready")
    sentences = client.get(f"/api/videos/{vid(1)}").json()["sentences"]
    assert sentences[0]["words"] == [["Hello", 1.0, 1.235], [" world.", 1.235, 2.0]]
    assert sentences[1]["words"] == [[" Second", 3.0, 3.5], [" one?", 3.5, 4.0]]
    assert sentences[2]["words"] is None


def test_legacy_database_gets_words_column(data_dir, fake):
    video_id = vid(7)
    data_dir.mkdir(parents=True)
    conn = db.connect(data_dir)
    try:
        conn.executescript(OLD_SCHEMA)
        conn.execute(
            "INSERT INTO videos(id, url, title, duration, status, progress, queued_at) "
            "VALUES (?, ?, 'Old', 10.0, 'ready', 100, ?)",
            (video_id, f"https://www.youtube.com/watch?v={video_id}", time.time()),
        )
        conn.execute(
            "INSERT INTO sentences VALUES (?, 0, 1.0, 2.0, 0.5, 2.2, 'Old sentence.')",
            (video_id,),
        )
        conn.execute("INSERT INTO translations VALUES (?, 0, '舊譯文')", (video_id,))
    finally:
        conn.close()
    assert "words" not in sentence_columns(data_dir)
    d = storage.video_dir(data_dir, video_id)
    d.mkdir(parents=True)
    (d / "audio.m4a").write_bytes(b"a" * 100)

    for _ in range(2):  # starting twice must not fail (idempotent migration)
        with TestClient(create_app(data_dir, fake)) as c:
            assert sentence_columns(data_dir).count("words") == 1
            body = c.get(f"/api/videos/{video_id}").json()
            assert body["status"] == "ready"
            assert body["sentences"] == [
                {
                    "idx": 0,
                    "start": 1.0,
                    "end": 2.0,
                    "clip_start": 0.5,
                    "clip_end": 2.2,
                    "text": "Old sentence.",
                    "words": None,
                    "translation": "舊譯文",
                }
            ]
