"""settings.json in the data dir: Gemini API key + model (design §4). Never log the key."""

import json
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from app import config
from app.translate import DEFAULT_PROMPT


@dataclass(frozen=True)
class Settings:
    api_key: str | None
    model: str
    translation_prompt: str | None = None  # None = use DEFAULT_PROMPT


def _path(data_dir: Path) -> Path:
    return Path(data_dir) / "settings.json"


def _norm_prompt(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return None if not text or text == DEFAULT_PROMPT.strip() else text


def load(data_dir: Path) -> Settings:
    try:
        raw = json.loads(_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    key = raw.get("api_key")
    model = raw.get("model")
    key = key.strip() if isinstance(key, str) else ""
    model = model.strip() if isinstance(model, str) else ""
    return Settings(
        api_key=key or None,
        model=model or config.DEFAULT_MODEL,
        translation_prompt=_norm_prompt(raw.get("translation_prompt")),
    )


def save(
    data_dir: Path,
    api_key: str | None = None,
    model: str | None = None,
    translation_prompt: str | None = None,
) -> Settings:
    """Update only the provided values; atomic write, file mode 0600.

    api_key/model: empty keeps the current value. translation_prompt: None keeps the current
    value; empty or equal to the default restores the default (stored as null)."""
    current = load(data_dir)
    key = api_key.strip() if api_key else ""
    mdl = model.strip() if model else ""
    prompt = current.translation_prompt
    if translation_prompt is not None:
        prompt = _norm_prompt(translation_prompt)
    new = Settings(
        api_key=key or current.api_key, model=mdl or current.model, translation_prompt=prompt
    )
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    target = _path(data_dir)
    tmp = data_dir / f".settings.{uuid.uuid4().hex}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "api_key": new.api_key,
                    "model": new.model,
                    "translation_prompt": new.translation_prompt,
                },
                f,
            )
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return new
