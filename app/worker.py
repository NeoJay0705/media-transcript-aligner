"""Background worker: one daemon thread, one job at a time (design §1, §3, §4)."""

import json
import logging
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

from app import db, storage
from app.pipeline import PipelineError, PipelineResult
from app.youtube import DownloadError

log = logging.getLogger(__name__)

PipelineFn = Callable[..., PipelineResult]


def _words_json(words: tuple[tuple[str, float, float], ...]) -> str | None:
    if not words:
        return None
    return json.dumps(
        [[text, round(start, 3), round(end, 3)] for text, start, end in words],
        ensure_ascii=False,
    )


class Worker:
    def __init__(self, data_dir: Path, pipeline_fn: PipelineFn) -> None:
        self.data_dir = Path(data_dir)
        self.pipeline_fn = pipeline_fn
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="mta-worker", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        self._wake.set()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)

    # -- internals -----------------------------------------------------

    def _run(self) -> None:
        conn = db.connect(self.data_dir)
        try:
            while not self._stop.is_set():
                self._wake.clear()
                try:
                    worked = self._process_next(conn)
                except Exception:  # noqa: BLE001 - keep the worker alive
                    log.exception("worker loop error")
                    worked = False
                    self._stop.wait(1.0)
                if not worked:
                    self._wake.wait()
        finally:
            conn.close()

    def _claim_next(self, conn: sqlite3.Connection) -> str | None:
        while not self._stop.is_set():
            row = conn.execute(
                "SELECT id FROM videos WHERE status='queued' ORDER BY queued_at, rowid LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            cur = conn.execute(
                "UPDATE videos SET status='downloading', progress=0, error=NULL "
                "WHERE id=? AND status='queued'",
                (row["id"],),
            )
            if cur.rowcount == 1:
                return row["id"]
        return None

    def _process_next(self, conn: sqlite3.Connection) -> bool:
        video_id = self._claim_next(conn)
        if video_id is None:
            return False
        log.info("processing %s", video_id)
        dest = storage.video_dir(self.data_dir, video_id)
        last: dict = {"stage": "downloading", "progress": 0.0}

        def on_stage(stage: str, progress: float) -> None:
            if stage == last["stage"] and progress < 100 and abs(progress - last["progress"]) < 1:
                return
            last["stage"], last["progress"] = stage, progress
            conn.execute(
                "UPDATE videos SET status=?, progress=? WHERE id=?", (stage, progress, video_id)
            )

        def on_title(title: str) -> None:
            conn.execute("UPDATE videos SET title=? WHERE id=?", (title, video_id))

        try:
            dest.mkdir(parents=True, exist_ok=True)
            result = self.pipeline_fn(video_id, dest, on_stage, on_title=on_title)
            with db.transaction(conn):
                conn.execute("DELETE FROM sentences WHERE video_id=?", (video_id,))
                conn.execute("DELETE FROM translations WHERE video_id=?", (video_id,))
                conn.executemany(
                    "INSERT INTO sentences("
                    "video_id, idx, start, end, clip_start, clip_end, text, words) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            video_id,
                            s.idx,
                            s.start,
                            s.end,
                            s.clip_start,
                            s.clip_end,
                            s.text,
                            _words_json(s.words),
                        )
                        for s in result.sentences
                    ],
                )
                conn.execute(
                    "UPDATE videos SET title=?, duration=?, status='ready', progress=100, "
                    "error=NULL WHERE id=?",
                    (result.title, result.duration, video_id),
                )
            log.info("ready %s (%d sentences)", video_id, len(result.sentences))
        except Exception as e:  # noqa: BLE001 - any failure marks the video failed
            log.exception("processing %s failed", video_id)
            if isinstance(e, PipelineError | DownloadError):
                message = str(e)
            else:
                message = f"處理失敗：{type(e).__name__}: {e}"
            storage.delete_video_dir(self.data_dir, video_id)
            conn.execute(
                "UPDATE videos SET status='failed', error=? WHERE id=?", (message, video_id)
            )
        return True
