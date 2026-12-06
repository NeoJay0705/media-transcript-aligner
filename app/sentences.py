"""Sentence building and playback ranges (design §3.2). Pure functions."""

from dataclasses import dataclass

SENTENCE_END_LABELS = (".", "?")
MIN_SENTENCE_SECONDS = 0.1
LEAD_SECONDS = 0.5
TAIL_SECONDS = 0.2
COLLAPSED_SECONDS = 0.02
MIN_WORD_SECONDS = 0.08


@dataclass(frozen=True)
class Word:
    text: str  # display text, may have a leading space, already punctuated
    start: float
    end: float
    label: str  # one of ".", ",", "?", ":" or "" (none)


@dataclass(frozen=True)
class Sentence:
    idx: int
    start: float
    end: float
    clip_start: float
    clip_end: float
    text: str
    words: tuple[tuple[str, float, float], ...] = ()  # (text, start, end) per word


def spread_collapsed(words: list[tuple[str, float, float]]) -> list[tuple[str, float, float]]:
    """Re-time collapsed words (end - start < COLLAPSED_SECONDS) of one sentence.

    Each maximal run R of consecutive collapsed words is spread over [P.end, N.start]
    (P/N = the words adjacent to R; R's own span when missing). If that is shorter than
    MIN_WORD_SECONDS per word, P (then N) is pulled into the run. The interval is split in
    proportion to max(1, number of alphanumeric characters). Texts never change.
    """
    t = [[start, end] for _, start, end in words]
    collapsed = [end - start < COLLAPSED_SECONDS for _, start, end in words]
    n_words = len(words)
    i = 0
    while i < n_words:
        if not collapsed[i]:
            i += 1
            continue
        j = i
        while j + 1 < n_words and collapsed[j + 1]:
            j += 1
        run = list(range(i, j + 1))
        p = i - 1 if i > 0 else None
        n = j + 1 if j + 1 < n_words else None
        lo = t[p][1] if p is not None else t[i][0]
        hi = t[n][0] if n is not None else t[j][1]
        if hi - lo < MIN_WORD_SECONDS * len(run) and p is not None:
            lo = t[p][0]
            run = [p, *run]
        if hi - lo < MIN_WORD_SECONDS * len(run) and n is not None:
            hi = t[n][1]
            run = [*run, n]
        hi = max(hi, lo)  # reversed input timestamps must not interpolate backwards
        weights = [max(1, sum(c.isalnum() for c in words[k][0])) for k in run]
        total = sum(weights)
        acc = 0
        for k, wt in zip(run, weights, strict=True):
            t[k][0] = lo + (hi - lo) * acc / total
            acc += wt
            t[k][1] = hi if acc == total else lo + (hi - lo) * acc / total
        i = j + 1
    return [(text, a, b) for (text, _, _), (a, b) in zip(words, t, strict=True)]


def _split(words: list[Word]) -> list[list[Word]]:
    groups: list[list[Word]] = []
    current: list[Word] = []
    for w in words:
        current.append(w)
        if w.label in SENTENCE_END_LABELS:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def _is_short(group: list[Word]) -> bool:
    return group[-1].end - group[0].start < MIN_SENTENCE_SECONDS


def _merge_short(groups: list[list[Word]]) -> list[list[Word]]:
    while len(groups) > 1:
        i = next((k for k, g in enumerate(groups) if _is_short(g)), None)
        if i is None:
            break
        if i < len(groups) - 1:
            groups[i : i + 2] = [groups[i] + groups[i + 1]]
        else:
            groups[i - 1 : i + 1] = [groups[i - 1] + groups[i]]
    return groups


def build_sentences(words: list[Word], duration: float) -> list[Sentence]:
    if not words:
        return []
    groups = _merge_short(_split(words))
    bounds = [(g[0].start, g[-1].end) for g in groups]
    sentences: list[Sentence] = []
    for i, g in enumerate(groups):
        start, end = bounds[i]
        prev_end = bounds[i - 1][1] if i > 0 else 0.0
        clip_start = max(start - LEAD_SECONDS, prev_end)
        clip_start = min(clip_start, start)
        next_start = bounds[i + 1][0] if i + 1 < len(groups) else duration
        clip_end = min(end + TAIL_SECONDS, next_start)
        clip_end = max(clip_end, end)
        clip_end = min(clip_end, duration)
        sentences.append(
            Sentence(
                idx=i,
                start=start,
                end=end,
                clip_start=clip_start,
                clip_end=clip_end,
                text="".join(w.text for w in g).strip(),
                words=tuple(spread_collapsed([(w.text, w.start, w.end) for w in g])),
            )
        )
    return sentences


def check_invariants(sentences: list[Sentence], duration: float) -> None:
    """Raise ValueError unless 0 <= clip_start < clip_end <= duration, start strictly
    increasing, and idx equals position."""
    prev_start: float | None = None
    for pos, s in enumerate(sentences):
        if s.idx != pos:
            raise ValueError(f"sentence at position {pos} has idx {s.idx}")
        if not (0 <= s.clip_start < s.clip_end <= duration):
            raise ValueError(
                f"sentence {pos}: need 0 <= clip_start < clip_end <= duration, got "
                f"clip_start={s.clip_start}, clip_end={s.clip_end}, duration={duration}"
            )
        if prev_start is not None and not s.start > prev_start:
            raise ValueError(
                f"sentence {pos}: start {s.start} is not greater than previous start {prev_start}"
            )
        prev_start = s.start
