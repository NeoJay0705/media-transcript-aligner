"""SQLite access (design §4). Every thread/request opens its own connection."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

STATUS_QUEUED = "queued"
PROCESSING_STATUSES = ("downloading", "transcribing", "segmenting")
STATUS_READY = "ready"
STATUS_FAILED = "failed"

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    title TEXT,
    duration REAL,
    status TEXT NOT NULL,
    progress REAL NOT NULL DEFAULT 0,
    error TEXT,
    queued_at REAL NOT NULL,
    last_opened_at REAL
);
CREATE TABLE IF NOT EXISTS sentences (
    video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    start REAL,
    end REAL,
    clip_start REAL,
    clip_end REAL,
    text TEXT,
    words TEXT,
    PRIMARY KEY (video_id, idx)
);
CREATE TABLE IF NOT EXISTS translations (
    video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    text TEXT NOT NULL,
    PRIMARY KEY (video_id, idx)
);
"""


def connect(data_dir: Path) -> sqlite3.Connection:
    """Open a new connection to data_dir/app.db (autocommit; use transaction() for atomicity)."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(data_dir / "app.db", timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")  # persistent; set once at startup
    for statement in SCHEMA.split(";"):
        if statement.strip():
            conn.execute(statement)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(sentences)")}
    if "words" not in columns:
        conn.execute("ALTER TABLE sentences ADD COLUMN words TEXT")


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE ... COMMIT, rolling back on any exception."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
