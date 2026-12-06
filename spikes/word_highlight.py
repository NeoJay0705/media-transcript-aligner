"""Spike: listening test for Whisper word timestamps (word highlight during playback).

Selection (deterministic, no randomness). Sentences: append words; a sentence ends when the
stripped word ends with '.', '?' or '!'. dur = last word end - first word start.
Base eligibility (fast, filler): >= 4 words and 2 <= dur <= 40 s.
Categories are picked in this order; a sentence already used is never reused:
  fast       : 3 eligible sentences with highest words/second (n_words / dur).
  filler     : 3 eligible sentences with most filler occurrences (tie ->
               earlier sentence). Fillers counted on lowercased, punctuation-stripped
               words: like, um, uh, and the bigrams "you know", "i mean", "kind of", "sort of"
               (scanned left to right, non-overlapping).
  after_pause: eligible sentences whose gap (prev sentence last end -> first start) >= 1.5 s;
               3 with the largest gaps.
  long       : >= 4 words and 20 <= dur <= 60 s; the 3 longest.
  example    : always added as 13th: the sentence containing 'steal your universe' whose first
               word starts nearest to 794 s (not subject to the filters).
Clip: clip_start = max(0, first_start - 0.5); clip_end = min(audio_duration, last_end + 0.2);
cut to mono 44.1 kHz PCM WAV (re-encoded, -ss/-to after -i = sample accurate).
Word times in clips.json are relative to clip_start.
Selection uses the ORIGINAL timestamps. Afterwards, collapsed words (end - start < 0.02 s) are
re-timed per sentence (fix_collapsed): each maximal run R of consecutive collapsed words is spread
over [P.end, N.start] (P/N = adjacent non-collapsed words); if that is < 0.08 s per word, P (then N)
is included in the redistribution. Split is proportional to max(1, #alphanumeric chars); affected
words get "estimated": true in clips.json.
"""
import json, re, shutil, subprocess
from pathlib import Path

SRC = Path("data/spike/OPZCQk8jF-I")
AUDIO = SRC / "OPZCQk8jF-I.m4a"
OUT = Path("data/spike/word_highlight")
PRE, POST = 0.5, 0.2

data = json.load(open(SRC / "whisper_large-v3_repunct.json"))
audio_dur = data["info"]["duration"]
words = [w for seg in data["segments"] for w in seg["words"]]

sents, cur = [], []
for w in words:
    cur.append(w)
    if w["word"].strip().endswith((".", "?", "!")):
        sents.append(cur); cur = []
if cur:
    sents.append(cur)

FILLER1 = {"like", "um", "uh"}
FILLER2 = {("you", "know"), ("i", "mean"), ("kind", "of"), ("sort", "of")}


def norm(s):
    return re.sub(r"[^\w']", "", s.lower())


def fillers(s):
    t = [norm(w["word"]) for w in s]
    c = i = 0
    while i < len(t):
        if i + 1 < len(t) and (t[i], t[i + 1]) in FILLER2:
            c += 1; i += 2
        else:
            c += t[i] in FILLER1; i += 1
    return c


rows = []
for i, s in enumerate(sents):
    fs, le = s[0]["start"], s[-1]["end"]
    rows.append(dict(idx=i, fs=fs, le=le, dur=le - fs, n=len(s),
                     wps=len(s) / (le - fs) if le > fs else 0.0,
                     gap=None if i == 0 else fs - sents[i - 1][-1]["end"],
                     fill=fillers(s),
                     text="".join(w["word"] for w in s).strip()))

used = set()
sel = []


def pick(cat, cands, key, k=3):
    cands = [r for r in cands if r["idx"] not in used]
    for r in sorted(cands, key=key)[:k]:
        used.add(r["idx"]); sel.append((cat, r))


ex = min((r for r in rows if "steal your universe" in r["text"].lower()), key=lambda r: abs(r["fs"] - 794))
used.add(ex["idx"])
elig = [r for r in rows if r["n"] >= 4 and 2 <= r["dur"] <= 40]
pick("fast", elig, lambda r: (-r["wps"], r["idx"]))
pick("filler", [r for r in elig if r["fill"] > 0], lambda r: (-r["fill"], r["idx"]))
pick("after_pause", [r for r in elig if r["gap"] is not None and r["gap"] >= 1.5], lambda r: (-r["gap"], r["idx"]))
pick("long", [r for r in rows if r["n"] >= 4 and 20 <= r["dur"] <= 60], lambda r: (-r["dur"], r["idx"]))
sel.append(("example", ex))

def fix_collapsed(sent):
    """Return [(start, end, estimated)] in absolute seconds for the words of one sentence."""
    t = [[w["start"], w["end"], False] for w in sent]
    zero = [w["end"] - w["start"] < 0.02 for w in sent]
    i = 0
    while i < len(sent):
        if not zero[i]:
            i += 1; continue
        j = i
        while j + 1 < len(sent) and zero[j + 1]:
            j += 1
        run = list(range(i, j + 1))
        p = i - 1 if i > 0 else None          # nearest non-collapsed before (adjacent by maximality)
        n = j + 1 if j + 1 < len(sent) else None
        lo = t[p][1] if p is not None else t[i][0]
        hi = t[n][0] if n is not None else t[j][1]
        if hi - lo < 0.08 * len(run) and p is not None:
            lo = t[p][0]; run = [p] + run
        if hi - lo < 0.08 * len(run) and n is not None:
            hi = t[n][1]; run = run + [n]
        wts = [max(1, sum(c.isalnum() for c in sent[k]["word"])) for k in run]
        acc = 0.0
        for k, wt in zip(run, wts):
            t[k][0] = lo + (hi - lo) * acc / sum(wts)
            acc += wt
            t[k][1] = lo + (hi - lo) * acc / sum(wts)
            t[k][2] = True
        i = j + 1
    return [tuple(x) for x in t]


OUT.mkdir(parents=True, exist_ok=True)
clips = []
for n, (cat, r) in enumerate(sel, 1):
    cs = max(0.0, r["fs"] - PRE)
    ce = min(audio_dur, r["le"] + POST)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(AUDIO),
                    "-ss", f"{cs:.3f}", "-to", f"{ce:.3f}", "-ac", "1", "-ar", "44100",
                    "-c:a", "pcm_s16le", str(OUT / f"clip_{n:02d}.wav")], check=True)
    fixed = fix_collapsed(sents[r["idx"]])
    clips.append(dict(n=n, category=cat, sentence_start=r["fs"], clip_start=cs, clip_end=ce,
                      text=r["text"],
                      words=[dict(text=w["word"].strip(), start=round(a - cs, 3), end=round(b - cs, 3),
                                  probability=w.get("probability"), estimated=est)
                             for w, (a, b, est) in zip(sents[r["idx"]], fixed)]))
    print(f"{n:02d} {cat:12s} {int(r['fs']//60):02d}:{int(r['fs']%60):02d} dur={r['dur']:.1f} "
          f"n={r['n']} wps={r['wps']:.2f} gap={r['gap']} fill={r['fill']} {r['text'][:60]}")

(OUT / "clips.json").write_text(json.dumps(clips, ensure_ascii=False, indent=1))
shutil.copy(Path(__file__).with_name("word_highlight.html"), OUT / "index.html")
