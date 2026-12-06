"""Per-video files under data/videos/<id>/ (design §4, §6)."""

import shutil
from pathlib import Path

from app.youtube import is_valid_video_id


def videos_root(data_dir: Path) -> Path:
    return Path(data_dir) / "videos"


def video_dir(data_dir: Path, video_id: str) -> Path:
    if not is_valid_video_id(video_id):
        raise ValueError(f"invalid video id: {video_id!r}")
    return videos_root(data_dir) / video_id


def dir_size_bytes(path: Path) -> int:
    """Total size of regular files below path; 0 if it does not exist."""
    total = 0
    for p in Path(path).rglob("*"):
        try:
            if p.is_file() and not p.is_symlink():
                total += p.stat().st_size
        except OSError:
            continue
    return total


def delete_video_dir(data_dir: Path, video_id: str) -> None:
    shutil.rmtree(video_dir(data_dir, video_id), ignore_errors=True)


def sweep_orphans(data_dir: Path, known_ids: set[str] | frozenset[str]) -> list[str]:
    """Remove directories under data_dir/videos whose name is not a known id."""
    root = videos_root(data_dir)
    removed: list[str] = []
    if not root.is_dir():
        return removed
    for entry in sorted(root.iterdir()):
        if entry.is_dir() and not entry.is_symlink() and entry.name not in known_ids:
            shutil.rmtree(entry, ignore_errors=True)
            removed.append(entry.name)
    return removed
