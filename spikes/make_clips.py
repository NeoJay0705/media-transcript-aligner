"""Cut 12 sentence clips (6 small-gap, 6 large-gap) per the agreed playback rule."""
import json, random, subprocess
from pathlib import Path

SRC = Path("data/spike/OPZCQk8jF-I")
AUDIO = SRC / "OPZCQk8jF-I.m4a"
OUT = Path("data/spike/clips")
PRE, POST = 0.5, 0.2

data = json.load(open(SRC / "whisper_large-v3_repunct.json"))
words = [w for seg in data["segments"] for w in seg["words"]]

sents, cur = [], []
for w in words:
    cur.append(w)
    if w["word"].strip().endswith((".", "?", "!")):
        sents.append(cur); cur = []
if cur:
    sents.append(cur)

rows = []
for i, s in enumerate(sents):
    fs, le = s[0]["start"], s[-1]["end"]
    prev_end = sents[i-1][-1]["end"] if i > 0 else None
    next_start = sents[i+1][0]["start"] if i + 1 < len(sents) else None
    cs = max(fs - PRE, prev_end if prev_end is not None else 0.0)
    ce = min(le + POST, next_start) if next_start is not None else le + POST
    rows.append(dict(idx=i, gap=None if prev_end is None else fs - prev_end,
                     cs=cs, ce=ce, fs=fs, le=le, n=len(s),
                     text="".join(w["word"] for w in s).strip()))

elig = [r for r in rows if r["gap"] is not None and r["n"] >= 4 and 2 <= r["le"] - r["fs"] <= 20]
small = [r for r in elig if r["gap"] < 0.5]
large = [r for r in elig if r["gap"] >= 0.5]
rng = random.Random(42)
sel = sorted(rng.sample(small, 6) + rng.sample(large, 6), key=lambda r: r["idx"])

OUT.mkdir(parents=True, exist_ok=True)
lines = []
for k, r in enumerate(sel, 1):
    nn = f"{k:02d}"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(AUDIO),
                    "-ss", f"{r['cs']:.3f}", "-t", f"{r['ce']-r['cs']:.3f}",
                    "-c:a", "aac", "-b:a", "96k", str(OUT / f"{nn}.m4a")], check=True)
    lines.append(f"{nn}\tsent={r['idx']}\tgap_to_prev={r['gap']:.2f}\tclip_start={r['cs']:.2f}\t"
                 f"clip_end={r['ce']:.2f}\tfirst_word.start={r['fs']:.2f}\tlast_word.end={r['le']:.2f}\t{r['text']}")
(OUT / "index.txt").write_text("\n".join(lines) + "\n")

# verification
ok = True
for k, r in enumerate(sel, 1):
    p = OUT / f"{k:02d}.m4a"
    d = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                       "-of", "default=nw=1:nk=1", str(p)]))
    exp = r["ce"] - r["cs"]
    good = abs(d - exp) <= 0.05
    ok &= good
    print(f"{k:02d} expected={exp:.3f} actual={d:.3f} diff={d-exp:+.3f} {'OK' if good else 'FAIL'}")
print("ALL OK" if ok else "SOME FAILED", f"| eligible small={len(small)} large={len(large)}")
