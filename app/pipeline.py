"""Processing pipeline: download -> transcribe -> punctuation -> sentences (design §3)."""

import gc
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.punctuation import Punctuator, RawWord
from app.sentences import Sentence, Word, build_sentences, check_invariants
from app.youtube import download_audio


class PipelineError(Exception):
    """A user-readable processing failure."""


@dataclass(frozen=True)
class PipelineResult:
    title: str
    duration: float
    sentences: list[Sentence]


def _release_gpu() -> None:
    gc.collect()
    try:
        import torch

        torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001 - releasing memory is best effort
        pass


def transcribe(
    audio_path: Path, on_progress: Callable[[float], None]
) -> tuple[list[RawWord], float]:
    from faster_whisper import WhisperModel

    model = WhisperModel("large-v3", device="cuda", compute_type="float16")
    try:
        segments, info = model.transcribe(
            str(audio_path), language="en", word_timestamps=True, vad_filter=True
        )
        duration = float(info.duration)
        words: list[RawWord] = []
        for seg in segments:
            words.extend(RawWord(w.word, w.start, w.end) for w in (seg.words or []))
            if duration > 0:
                on_progress(max(0.0, min(100.0, seg.end / duration * 100)))
        return words, duration
    finally:
        del model
        _release_gpu()


def punctuate(raw_words: list[RawWord]) -> list[Word]:
    punctuator = Punctuator()
    try:
        return punctuator.restore(raw_words)
    finally:
        punctuator.close()
        del punctuator
        _release_gpu()


def run_pipeline(
    video_id: str,
    dest_dir: Path,
    on_stage: Callable[[str, float], None],
    on_title: Callable[[str], None] | None = None,
) -> PipelineResult:
    on_stage("downloading", 0)
    dl = download_audio(video_id, dest_dir, lambda p: on_stage("downloading", p))
    if on_title is not None:
        on_title(dl.title)
    on_stage("downloading", 100)

    on_stage("transcribing", 0)
    raw_words, duration = transcribe(dl.path, lambda p: on_stage("transcribing", p))
    if not raw_words:
        raise PipelineError("沒有辨識到語音")
    on_stage("transcribing", 100)

    on_stage("segmenting", 0)
    words = punctuate(raw_words)
    sentences = build_sentences(words, duration)
    check_invariants(sentences, duration)
    on_stage("segmenting", 100)
    return PipelineResult(title=dl.title, duration=duration, sentences=sentences)
