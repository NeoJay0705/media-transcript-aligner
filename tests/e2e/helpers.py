"""Shared pieces for the Playwright tests: live server, fake pipeline, fixtures, seeding."""

import asyncio
import json
import shutil
import socket
import subprocess
import threading
import time
from collections import defaultdict
from pathlib import Path

import uvicorn

from app import db, storage
from app.main import create_app
from app.pipeline import PipelineError, PipelineResult
from app.sentences import Sentence, Word, build_sentences

PLAYER_VIDEO_ID = "PLAYER_aaaa"  # 11 chars
CHROMIUM_ARGS = ["--autoplay-policy=no-user-gesture-required"]

# (start, end) of the fixture sentences. Gap to previous sentence:
#   1: 0.4 s (< 0.5), 2: exactly 0, 3: 0.8 s (>= 0.7), others 0.1 s.
# The last sentence's end is set from the real audio duration (see player_sentences).
PLAN = [
    (0.8, 1.8),
    (2.2, 3.2),
    (3.2, 4.2),
    (5.0, 6.0),
    (6.1, 6.9),
    (7.0, 7.8),
    (7.9, 8.7),
    (8.8, 9.6),
    (9.7, 10.4),
    (10.5, 11.2),
]


def make_audio(path: Path, seconds: float = 12.1) -> float:
    """Generate an AAC m4a (moov first, like the app's downloads); return ffprobe's duration."""
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
            "-c:a", "aac", "-movflags", "+faststart", str(path),
        ],
        check=True,
    )  # fmt: skip
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1", str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout  # fmt: skip
    return float(out)


def player_sentences(duration: float) -> list[Sentence]:
    """Sentences built with build_sentences; the last one ends 0.1 s before the audio ends, so
    its clip_end is limited by the audio duration (end + 0.2 > duration)."""
    plan = [*PLAN, (11.3, duration - 0.1)]
    words: list[Word] = []
    for n, (start, end) in enumerate(plan):
        mid = (start + end) / 2
        words.append(Word(f" Sentence{n}", start, mid, ""))
        words.append(Word(" goes here.", mid, end, "."))
    sentences = build_sentences(words, duration)
    assert len(sentences) == len(plan)
    last = sentences[-1]
    assert last.clip_end == duration and last.end + 0.2 > duration
    assert sentences[2].start == sentences[1].end  # gap of exactly 0
    return sentences


def seed_video(
    data_dir: Path,
    video_id: str,
    *,
    status: str = "ready",
    title: str | None = "Some title",
    duration: float | None = 10.0,
    error: str | None = None,
    last_opened_at: float | None = None,
    sentences: list[Sentence] | None = None,
    audio: Path | int | None = None,
    with_words: bool = False,
) -> None:
    """Insert a row (and optionally sentences + audio file). Call before the server starts.

    with_words=True stores each sentence's `words` (empty -> NULL); by default words stay NULL."""
    conn = db.connect(data_dir)
    try:
        db.init_schema(conn)
        conn.execute(
            "INSERT INTO videos(id, url, title, duration, status, progress, error, queued_at, "
            "last_opened_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                video_id,
                f"https://www.youtube.com/watch?v={video_id}",
                title,
                duration,
                status,
                100 if status == "ready" else 0,
                error,
                time.time(),
                last_opened_at,
            ),
        )
        for s in sentences or []:
            conn.execute(
                "INSERT INTO sentences(video_id, idx, start, end, clip_start, clip_end, text,"
                " words) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    video_id,
                    s.idx,
                    s.start,
                    s.end,
                    s.clip_start,
                    s.clip_end,
                    s.text,
                    json.dumps([list(w) for w in s.words]) if with_words and s.words else None,
                ),  # fmt: skip
            )
    finally:
        conn.close()
    if audio is not None:
        d = storage.video_dir(data_dir, video_id)
        d.mkdir(parents=True, exist_ok=True)
        if isinstance(audio, int):
            (d / "audio.m4a").write_bytes(b"\x01" * audio)
        else:
            shutil.copy(audio, d / "audio.m4a")


class ControlledPipeline:
    """Fake pipeline: stops at transcribing 45% while a gate is closed; can be made to fail."""

    def __init__(self) -> None:
        self.gates: dict[str, threading.Event] = {}
        self.reached: dict[str, threading.Event] = defaultdict(threading.Event)
        self.fail_ids: set[str] = set()

    def block(self, video_id: str) -> None:
        self.gates[video_id] = threading.Event()

    def release(self, video_id: str) -> None:
        self.gates[video_id].set()

    def release_all(self) -> None:
        for gate in self.gates.values():
            gate.set()

    def __call__(self, video_id, dest_dir, on_stage, on_title=None):
        on_stage("downloading", 0)
        if on_title:
            on_title(f"Title {video_id}")
        on_stage("downloading", 100)
        on_stage("transcribing", 45)
        gate = self.gates.get(video_id)
        if gate is not None:
            self.reached[video_id].set()
            if not gate.wait(30):
                raise RuntimeError("test gate timeout")
        if video_id in self.fail_ids:
            raise PipelineError("fake failure")
        (Path(dest_dir) / "audio.m4a").write_bytes(b"\x01" * 4096)
        on_stage("segmenting", 100)
        return PipelineResult(
            title=f"Title {video_id}",
            duration=10.0,
            sentences=[Sentence(0, 1.0, 2.0, 0.5, 2.2, "Hello world.")],
        )


class LiveServer:
    """uvicorn serving create_app(...) in a background thread on a free localhost port."""

    def __init__(self, data_dir: Path, pipeline_fn, **app_kwargs) -> None:
        """app_kwargs go to create_app (e.g. llm_transport, gemini_base_url)."""
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        config = uvicorn.Config(
            create_app(data_dir, pipeline_fn, **app_kwargs), log_level="warning", lifespan="on"
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(
            target=lambda: asyncio.run(self.server.serve(sockets=[self.sock])), daemon=True
        )

    def start(self) -> "LiveServer":
        self.thread.start()
        deadline = time.time() + 15
        while not self.server.started:
            if time.time() > deadline or not self.thread.is_alive():
                raise RuntimeError("server did not start")
            time.sleep(0.02)
        return self

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(15)
        self.sock.close()
