"""YouTube URL parsing and audio download."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}
_SHORT_HOST = "youtu.be"


def is_valid_video_id(s: str) -> bool:
    # fullmatch: "$" alone would accept a trailing newline
    return isinstance(s, str) and VIDEO_ID_RE.fullmatch(s) is not None


def parse_video_id(url: str) -> str:
    """Return the 11-char video id of a YouTube URL or raise ValueError."""
    text = url.strip() if isinstance(url, str) else ""
    if not text:
        raise ValueError("empty URL")
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError as e:
        raise ValueError(f"invalid URL: {url!r}") from e
    if parts.scheme not in ("http", "https"):
        raise ValueError(f"unsupported scheme in URL: {url!r}")
    if port is not None or parts.username or parts.password:
        raise ValueError(f"unsupported URL: {url!r}")

    candidate = ""
    segments = [s for s in parts.path.split("/") if s != ""]
    if host == _SHORT_HOST:
        if len(segments) == 1:
            candidate = segments[0]
    elif host in _HOSTS:
        if parts.path == "/watch":
            candidate = (parse_qs(parts.query).get("v") or [""])[0]
        elif len(segments) == 2 and segments[0] in ("shorts", "live"):
            candidate = segments[1]
    else:
        raise ValueError(f"not a YouTube host: {host!r}")

    if not is_valid_video_id(candidate):
        raise ValueError(f"no valid video id in URL: {url!r}")
    return candidate


def canonical_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


class DownloadError(Exception):
    """Download failed; the message is short and user-readable."""


@dataclass(frozen=True)
class DownloadResult:
    title: str
    path: Path


def download_audio(
    video_id: str, dest_dir: Path, on_progress: Callable[[float], None]
) -> DownloadResult:
    """Download the m4a audio of a video to dest_dir/audio.m4a (design §3)."""
    if not is_valid_video_id(video_id):
        raise DownloadError(f"無效的影片 ID：{video_id!r}")
    import yt_dlp

    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / "audio.m4a"

    def hook(d: dict) -> None:
        if d.get("status") != "downloading":
            return
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        done = d.get("downloaded_bytes")
        if total and done is not None:
            on_progress(max(0.0, min(100.0, done / total * 100)))

    opts = {
        "format": "bestaudio[ext=m4a]",
        "noplaylist": True,
        "outtmpl": str(path).replace("%", "%%"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "progress_hooks": [hook],
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(canonical_url(video_id), download=True)
    except yt_dlp.utils.YoutubeDLError as e:
        msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).strip().splitlines()
        raise DownloadError(f"下載失敗：{msg[-1] if msg else type(e).__name__}") from e
    if not path.is_file():
        raise DownloadError("下載失敗：找不到音訊檔")
    return DownloadResult(title=str((info or {}).get("title") or video_id), path=path)
