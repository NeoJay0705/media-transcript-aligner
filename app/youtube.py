"""YouTube URL parsing (downloading lives elsewhere)."""

import re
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
