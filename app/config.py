"""Runtime configuration. The host is fixed; only the port and data dir are overridable."""

import os
from pathlib import Path

HOST = "127.0.0.1"
PORT = int(os.environ.get("MTA_PORT", "8000"))

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("MTA_DATA_DIR") or REPO_ROOT / "data")

STATIC_DIR = Path(__file__).resolve().parent / "static"

GEMINI_BASE_URL = (
    os.environ.get("MTA_GEMINI_BASE_URL")
    or "https://generativelanguage.googleapis.com/v1beta/openai"
)
DEFAULT_MODEL = "gemini-3.5-flash-lite"
