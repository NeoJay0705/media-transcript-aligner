"""FastAPI app: REST API, media, static files, startup flow (design §1, §3, §5, §6)."""

import fcntl
import json
import logging
import os
import sqlite3
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import config, db, settings, storage, translate
from app.worker import Worker
from app.youtube import canonical_url, is_valid_video_id, parse_video_id

log = logging.getLogger("app")

PROCESSING = db.PROCESSING_STATUSES
_PROCESSING_SQL = ", ".join(f"'{s}'" for s in PROCESSING)


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message


class UrlBody(BaseModel):
    url: str


class SettingsBody(BaseModel):
    api_key: str | None = None
    model: str | None = None
    translation_prompt: str | None = None


class TranslateBody(BaseModel):
    context_n: int = Field(default=3, ge=0, le=10)


def _check_id(video_id: str) -> str:
    if not is_valid_video_id(video_id):
        raise ApiError(400, "invalid_id", "影片 ID 格式不正確")
    return video_id


def _acquire_lock(data_dir: Path) -> int:
    data_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(data_dir / ".lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        log.error("另一個服務已在使用資料目錄 %s（無法取得 .lock）；結束", data_dir)
        raise SystemExit(1) from None
    return fd


def _recover(data_dir: Path, conn: sqlite3.Connection) -> None:
    """Design §3 startup: interrupted jobs and missing audio become failed."""
    rows = conn.execute(f"SELECT id FROM videos WHERE status IN ({_PROCESSING_SQL})").fetchall()
    for row in rows:
        storage.delete_video_dir(data_dir, row["id"])
        conn.execute("UPDATE videos SET status='failed', error='服務中斷' WHERE id=?", (row["id"],))
    rows = conn.execute("SELECT id FROM videos WHERE status='ready'").fetchall()
    for row in rows:
        if not (storage.video_dir(data_dir, row["id"]) / "audio.m4a").is_file():
            storage.delete_video_dir(data_dir, row["id"])
            conn.execute(
                "UPDATE videos SET status='failed', error='檔案遺失' WHERE id=?", (row["id"],)
            )


def create_app(
    data_dir: Path | None = None,
    pipeline_fn: Callable | None = None,
    llm_transport: httpx.BaseTransport | None = None,
    gemini_base_url: str | None = None,
) -> FastAPI:
    data = Path(data_dir) if data_dir is not None else config.DATA_DIR
    base_url = gemini_base_url or config.GEMINI_BASE_URL
    settings_lock = threading.Lock()
    mutation_lock = threading.Lock()  # serialises POST/DELETE so row and dir changes stay paired

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        fn = pipeline_fn
        if fn is None:
            from app.pipeline import run_pipeline

            fn = run_pipeline
        lock_fd = _acquire_lock(data)
        worker: Worker | None = None
        try:
            conn = db.connect(data)
            try:
                db.init_schema(conn)
                _recover(data, conn)
                known = {r["id"] for r in conn.execute("SELECT id FROM videos")}
            finally:
                conn.close()
            removed = storage.sweep_orphans(data, known)
            if removed:
                log.info("removed orphan directories: %s", removed)
            worker = Worker(data, fn)
            worker.start()
            worker.wake()
            app.state.worker = worker
            yield
        finally:
            if worker is not None:
                worker.stop()
            os.close(lock_fd)  # closing the fd releases the flock

    app = FastAPI(lifespan=lifespan)

    # -- helpers -------------------------------------------------------

    def open_db() -> sqlite3.Connection:
        return db.connect(data)

    def video_json(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "url": row["url"],
            "title": row["title"],
            "duration": row["duration"],
            "status": row["status"],
            "progress": row["progress"],
            "error": row["error"],
            "size_bytes": storage.dir_size_bytes(storage.video_dir(data, row["id"])),
            "last_opened_at": row["last_opened_at"],
            "queued_at": row["queued_at"],
        }

    def get_row(conn: sqlite3.Connection, video_id: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM videos WHERE id=?", (video_id,)).fetchone()
        if row is None:
            raise ApiError(404, "not_found", "找不到這部影片")
        return row

    def wake_worker() -> None:
        worker = getattr(app.state, "worker", None)
        if worker is not None:
            worker.wake()

    # -- errors --------------------------------------------------------

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            {"error": exc.code, "message": exc.message}, status_code=exc.status_code
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        if request.method == "POST" and request.url.path == "/api/videos":
            return JSONResponse(
                {"error": "invalid_url", "message": "不是有效的 YouTube 網址"}, status_code=400
            )
        return JSONResponse(
            {"error": "invalid_request", "message": "請求格式錯誤"}, status_code=400
        )

    # -- API -----------------------------------------------------------

    @app.post("/api/videos")
    def submit_video(body: UrlBody) -> dict:
        try:
            video_id = parse_video_id(body.url)
        except ValueError:
            raise ApiError(400, "invalid_url", "不是有效的 YouTube 網址") from None
        conn = open_db()
        try:
            with mutation_lock:
                row = conn.execute("SELECT * FROM videos WHERE id=?", (video_id,)).fetchone()
                if row is None:
                    conn.execute(
                        "INSERT INTO videos(id, url, status, progress, queued_at) "
                        "VALUES (?, ?, 'queued', 0, ?)",
                        (video_id, canonical_url(video_id), time.time()),
                    )
                    wake_worker()
                elif row["status"] == db.STATUS_FAILED:
                    # the row is failed, so no worker touches the dir; clear it before requeueing
                    storage.delete_video_dir(data, video_id)
                    with db.transaction(conn):
                        cur = conn.execute(
                            "UPDATE videos SET status='queued', progress=0, error=NULL, "
                            "queued_at=? WHERE id=? AND status='failed'",
                            (time.time(), video_id),
                        )
                        if cur.rowcount == 1:
                            conn.execute("DELETE FROM sentences WHERE video_id=?", (video_id,))
                            conn.execute("DELETE FROM translations WHERE video_id=?", (video_id,))
                    wake_worker()
                return video_json(get_row(conn, video_id))
        finally:
            conn.close()

    @app.get("/api/videos")
    def list_videos() -> dict:
        conn = open_db()
        try:
            rows = conn.execute("SELECT * FROM videos").fetchall()
        finally:
            conn.close()
        active = [r for r in rows if r["status"] == "queued" or r["status"] in PROCESSING]
        rest = [r for r in rows if r["status"] not in ("queued", *PROCESSING)]
        active.sort(key=lambda r: r["queued_at"])
        rest.sort(key=lambda r: r["queued_at"], reverse=True)
        opened = sorted(
            (r for r in rest if r["last_opened_at"] is not None),
            key=lambda r: r["last_opened_at"],
            reverse=True,
        )  # stable sorts keep queued_at desc as the tie-break
        rest = opened + [r for r in rest if r["last_opened_at"] is None]
        videos = [video_json(r) for r in active + rest]
        return {"videos": videos, "total_size_bytes": sum(v["size_bytes"] for v in videos)}

    def settings_json(s: settings.Settings) -> dict:
        return {
            "model": s.model,
            "api_key_set": s.api_key is not None,
            "translation_prompt": s.translation_prompt or translate.DEFAULT_PROMPT,
            "default_translation_prompt": translate.DEFAULT_PROMPT,
        }

    @app.get("/api/settings")
    def get_settings() -> dict:
        return settings_json(settings.load(data))

    @app.put("/api/settings")
    def put_settings(body: SettingsBody) -> dict:
        with settings_lock:
            return settings_json(
                settings.save(
                    data,
                    api_key=body.api_key,
                    model=body.model,
                    translation_prompt=body.translation_prompt,
                )
            )

    # must be registered before the greedy /api/videos/{video_id:path} routes
    @app.post("/api/videos/{video_id}/sentences/{idx}/translate")
    def translate_sentence(video_id: str, idx: int, body: TranslateBody | None = None) -> dict:
        context_n = body.context_n if body is not None else 3
        _check_id(video_id)
        conn = open_db()
        try:
            row = get_row(conn, video_id)
            if row["status"] != db.STATUS_READY:
                raise ApiError(409, "not_ready", "影片尚未處理完成")
            target = conn.execute(
                "SELECT text FROM sentences WHERE video_id=? AND idx=?", (video_id, idx)
            ).fetchone()
            if target is None:
                raise ApiError(404, "not_found", "找不到這個句子")
            cfg = settings.load(data)
            if cfg.api_key is None:
                raise ApiError(400, "no_api_key", "請先到設定頁填入 API key")
            previous = [
                r["text"]
                for r in conn.execute(
                    "SELECT text FROM sentences WHERE video_id=? AND idx>=? AND idx<? ORDER BY idx",
                    (video_id, max(0, idx - context_n), idx),
                )
            ]
            following = [
                r["text"]
                for r in conn.execute(
                    "SELECT text FROM sentences WHERE video_id=? AND idx>? AND idx<=? ORDER BY idx",
                    (video_id, idx, idx + context_n),
                )
            ]
        finally:
            conn.close()
        try:
            text = translate.translate(
                cfg.api_key,
                cfg.model,
                translate.build_messages(
                    cfg.translation_prompt or translate.DEFAULT_PROMPT,
                    previous,
                    target["text"],
                    following,
                ),
                base_url,
                transport=llm_transport,
            )
        except translate.QuotaExceeded:
            raise ApiError(429, "quota_exceeded", "已達額度上限，稍後再試") from None
        except translate.InvalidApiKey:
            raise ApiError(400, "invalid_api_key", "API key 無效") from None
        except translate.LlmTimeout:
            raise ApiError(504, "llm_timeout", "翻譯逾時，請重試或改用較快的模型") from None
        except translate.LlmError:
            raise ApiError(502, "llm_error", "翻譯失敗，請重試") from None
        conn = open_db()
        try:
            try:
                conn.execute(
                    "INSERT INTO translations(video_id, idx, text) VALUES (?, ?, ?) "
                    "ON CONFLICT(video_id, idx) DO UPDATE SET text=excluded.text",
                    (video_id, idx, text),
                )
            except sqlite3.IntegrityError:  # video deleted while the request was in flight
                raise ApiError(404, "not_found", "找不到這部影片") from None
        finally:
            conn.close()
        return {"idx": idx, "translation": text}

    @app.get("/api/videos/{video_id:path}")
    def get_video(video_id: str) -> dict:
        _check_id(video_id)
        conn = open_db()
        try:
            row = get_row(conn, video_id)
            if row["status"] != db.STATUS_READY:
                return video_json(row)
            conn.execute("UPDATE videos SET last_opened_at=? WHERE id=?", (time.time(), video_id))
            data_out = video_json(get_row(conn, video_id))
            sentences = conn.execute(
                "SELECT s.idx, s.start, s.end, s.clip_start, s.clip_end, s.text, s.words, "
                "t.text AS translation FROM sentences s "
                "LEFT JOIN translations t ON t.video_id = s.video_id AND t.idx = s.idx "
                "WHERE s.video_id=? ORDER BY s.idx",
                (video_id,),
            ).fetchall()
            data_out["sentences"] = []
            for r in sentences:
                item = dict(r)
                item["words"] = json.loads(r["words"]) if r["words"] else None
                data_out["sentences"].append(item)
            return data_out
        finally:
            conn.close()

    @app.delete("/api/videos/{video_id:path}")
    def delete_video(video_id: str) -> Response:
        _check_id(video_id)
        conn = open_db()
        try:
            with mutation_lock:
                cur = conn.execute(
                    "DELETE FROM videos WHERE id=? AND status IN ('queued','ready','failed')",
                    (video_id,),
                )
                if cur.rowcount == 0:
                    get_row(conn, video_id)  # 404 if it does not exist
                    raise ApiError(409, "processing", "處理中無法刪除")
                storage.delete_video_dir(data, video_id)
        finally:
            conn.close()
        return Response(status_code=204)

    @app.get("/media/{video_id:path}/audio.m4a")
    def get_audio(video_id: str) -> FileResponse:
        _check_id(video_id)
        path = storage.video_dir(data, video_id) / "audio.m4a"
        if not path.is_file():
            raise ApiError(404, "not_found", "找不到音訊檔")
        return FileResponse(path, media_type="audio/mp4")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(config.STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")
    return app


app = create_app()
