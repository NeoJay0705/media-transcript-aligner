"""T-P1: full pipeline on a real video (network + GPU, ~5 min)."""

import statistics
import time

import pytest

from app import pipeline
from app.sentences import COLLAPSED_SECONDS, check_invariants

pytestmark = pytest.mark.gpu

VIDEO_ID = "OPZCQk8jF-I"


def test_pipeline_real_video(tmp_path, monkeypatch):
    events: list[tuple[str, float, float]] = []  # (stage, progress, time)
    t0 = time.time()

    def recorder(stage: str, progress: float) -> None:
        events.append((stage, progress, time.time() - t0))

    captured: dict = {}
    real_transcribe = pipeline.transcribe
    real_punctuate = pipeline.punctuate

    def spy_transcribe(audio_path, on_progress):
        raw, duration = real_transcribe(audio_path, on_progress)
        captured["raw"] = list(raw)
        return raw, duration

    def spy_punctuate(raw_words):
        words = real_punctuate(raw_words)
        captured["words"] = words
        return words

    monkeypatch.setattr(pipeline, "transcribe", spy_transcribe)
    monkeypatch.setattr(pipeline, "punctuate", spy_punctuate)

    dest = tmp_path / VIDEO_ID
    result = pipeline.run_pipeline(VIDEO_ID, dest, recorder)

    assert (dest / "audio.m4a").is_file()
    assert abs(result.duration - 3772.2) <= 1.0, result.duration

    # punctuation invariant: same count, same timestamps
    raw, words = captured["raw"], captured["words"]
    assert len(raw) > 0 and len(words) == len(raw)
    assert [(w.start, w.end) for w in words] == [(r.start, r.end) for r in raw]

    sentences = result.sentences
    check_invariants(sentences, result.duration)

    # T-W4: per-sentence word timings
    n_words = 0
    for s in sentences:
        assert len(s.words) > 0, f"sentence {s.idx} has no words"
        assert "".join(w[0] for w in s.words).strip() == s.text, f"sentence {s.idx} text"
        starts = [w[1] for w in s.words]
        assert starts == sorted(starts), f"sentence {s.idx} word starts decrease"
        assert all(w[1] <= w[2] for w in s.words), f"sentence {s.idx} word start > end"
        n_words += len(s.words)
    assert n_words == len(words)
    collapsed_raw = sum(1 for w in words if w.end - w.start < COLLAPSED_SECONDS)
    collapsed_after = sum(1 for s in sentences for w in s.words if w[2] - w[1] < COLLAPSED_SECONDS)
    print(f"\ncollapsed words: raw={collapsed_raw} after_spread={collapsed_after} of {n_words}")
    assert collapsed_after < collapsed_raw

    durations = [s.end - s.start for s in sentences]
    median = statistics.median(durations)

    # stage order and per-stage progress
    stages: list[str] = []
    for stage, _p, _t in events:
        if not stages or stages[-1] != stage:
            stages.append(stage)
    timings = {}
    for st in stages:
        ts = [t for s, _p, t in events if s == st]
        timings[st] = ts[-1] - ts[0]
        ps = [p for s, p, _t in events if s == st]
        assert ps == sorted(ps), f"{st} progress decreased"
        assert all(0 <= p <= 100 for p in ps)
        if st in ("downloading", "transcribing"):
            assert ps[-1] >= 99, f"{st} ended at {ps[-1]}"
            assert any(0 < p < 100 for p in ps), f"{st} reported no intermediate progress: {ps}"

    print(
        f"\ntitle={result.title!r} duration={result.duration:.2f}"
        f"\nwords={len(raw)} sentences={len(sentences)}"
        f"\nmedian_sentence_s={median:.2f} max_sentence_s={max(durations):.2f}"
        f"\nlast_end={sentences[-1].end:.2f}"
        f"\nstage order={stages}"
        f"\nstage timings (s)={ {k: round(v, 1) for k, v in timings.items()} }"
        f"\ntotal={time.time() - t0:.1f}s"
    )

    assert stages == ["downloading", "transcribing", "segmenting"]
    # Whisper decoding varies run to run (observed 375-396); ±10% of the spike's 378.
    assert 340 <= len(sentences) <= 416, len(sentences)
    assert abs(median - 6.11) <= 0.5, median
    assert abs(sentences[-1].end - 3764.13) <= 1.0, sentences[-1].end
