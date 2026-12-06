"""Punctuation restoration (design §3.1, ported from spikes/repunctuate.py)."""

import gc
import re
from typing import NamedTuple

from app.sentences import Word

KEEP_LABELS = (".", ",", "?", ":")
_TRAILING_PUNCT = re.compile(r"[.,?!:;]+$")


class RawWord(NamedTuple):
    text: str  # as produced by Whisper, usually with a leading space
    start: float
    end: float


class PunctuationError(Exception):
    """The punctuation stage violated its invariant."""


def model_input(text: str) -> str:
    t = _TRAILING_PUNCT.sub("", text.strip()).lower()
    # predict() joins words with " ", so an inner space would break the 1:1 mapping
    t = re.sub(r"\s+", "_", t)
    return t if t else "x"


def apply_labels(raw_words: list[RawWord], labels: list[str]) -> list[Word]:
    if len(labels) != len(raw_words):
        raise PunctuationError(f"label count {len(labels)} != word count {len(raw_words)}")
    out: list[Word] = []
    for w, lab in zip(raw_words, labels, strict=True):
        lab = lab if isinstance(lab, str) and lab in KEEP_LABELS else ""
        base = _TRAILING_PUNCT.sub("", w.text.rstrip())
        out.append(Word(text=base + lab, start=w.start, end=w.end, label=lab))
    return out


def check_words(raw_words: list[RawWord], words: list[Word]) -> None:
    if len(words) != len(raw_words):
        raise PunctuationError(f"word count changed: {len(raw_words)} -> {len(words)}")
    for i, (r, w) in enumerate(zip(raw_words, words, strict=True)):
        if r.start != w.start or r.end != w.end:
            raise PunctuationError(f"word {i}: timestamps changed")


class Punctuator:
    """Loads the model on construction; call close() to release it."""

    def __init__(self) -> None:
        from deepmultilingualpunctuation import PunctuationModel

        self._model = PunctuationModel()

    def restore(self, raw_words: list[RawWord]) -> list[Word]:
        if not raw_words:
            return []
        if self._model is None:
            raise PunctuationError("model already closed")
        tagged = self._model.predict([model_input(w.text) for w in raw_words])
        words = apply_labels(raw_words, [str(t[1]) for t in tagged])
        check_words(raw_words, words)
        return words

    def close(self) -> None:
        self._model = None
        gc.collect()
        try:
            import torch

            torch.cuda.empty_cache()
        except Exception:  # noqa: BLE001 - releasing memory is best effort
            pass
