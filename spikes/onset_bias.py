"""Spike: measure systematic bias of Whisper word timestamps vs. acoustic onset/offset energy.
bias = whisper_time - acoustic_time (negative: Whisper earlier than the sound).
Frames: 16 kHz mono, 20 ms window, 10 ms hop; frame time = frame centre."""
import json, random, subprocess
import numpy as np
from pathlib import Path

SRC = Path("data/spike/OPZCQk8jF-I")
SR, HOP, WIN = 16000, 160, 320
FT = HOP / SR

raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(SRC / "OPZCQk8jF-I.m4a"), "-ac", "1",
                      "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
x = np.frombuffer(raw, dtype=np.float32)
nf = (len(x) - WIN) // HOP + 1
idx = np.arange(nf)[:, None] * HOP + np.arange(WIN)[None, :]
db = 10 * np.log10(np.mean(x[idx] ** 2, axis=1) + 1e-10)
tc = np.arange(nf) * FT + WIN / SR / 2  # frame centre times

data = json.load(open(SRC / "whisper_large-v3_repunct.json"))
W = [w for s in data["segments"] for w in s["words"]]


def fr(t0, t1):
    """frame indices with centre in [t0, t1]"""
    return np.nonzero((tc >= t0) & (tc <= t1))[0]


def runs_ok(above, k=3):
    """bool array: position i is the start of a run of >= k True; and end of run of >= k True"""
    n = len(above)
    st = np.zeros(n, bool); en = np.zeros(n, bool)
    for i in range(n):
        if above[i:i + k].all() and i + k <= n: st[i] = True
        if i - k + 1 >= 0 and above[i - k + 1:i + 1].all(): en[i] = True
    return st, en


def cands(kind):
    out = []
    for i, w in enumerate(W):
        if w["end"] - w["start"] < 0.1 or w["probability"] < 0.5: continue
        if kind == "start":
            if i == 0 or w["start"] - W[i - 1]["end"] < 0.5: continue
        else:
            if i == len(W) - 1 or W[i + 1]["start"] - w["end"] < 0.5: continue
        out.append(i)
    return out


def onset(i, thr):
    w, p = W[i], W[i - 1]
    g = fr(p["end"], w["start"] - 0.05)
    if len(g) * FT < 0.2: return None
    nfl = np.percentile(db[g], 20)
    f = fr(max(w["start"] - 0.8, p["end"]), w["start"] + 0.8)
    st, _ = runs_ok(db[f] > nfl + thr)
    h = np.nonzero(st)[0]
    return None if len(h) == 0 else tc[f[h[0]]]


def offset(i, thr):
    w, n = W[i], W[i + 1]
    g = fr(w["end"] + 0.05, n["start"])
    if len(g) * FT < 0.2: return None
    nfl = np.percentile(db[g], 20)
    f = fr(w["end"] - 0.8, min(w["end"] + 0.8, n["start"]))
    _, en = runs_ok(db[f] > nfl + thr)
    h = np.nonzero(en)[0]
    return None if len(h) == 0 else tc[f[h[-1]]]


def measure(kind, thr):
    res = []
    for i in cands(kind):
        if kind == "start":
            o = onset(i, thr)
            if o is not None: res.append((i, W[i]["start"] - o))
        else:
            o = offset(i, thr)
            if o is not None: res.append((i, W[i]["end"] - o))
    return res


def report(name, res):
    b = np.array([r[1] for r in res])
    print(f"\n== {name}: candidates={len(cands('start' if 'start' in name else 'end'))} measured={len(b)}")
    print(f"median={np.median(b)*1000:.0f} ms  p25={np.percentile(b,25)*1000:.0f}  p75={np.percentile(b,75)*1000:.0f}  mean={b.mean()*1000:.0f}")
    edges = np.arange(-0.8, 0.9, 0.1)
    h, _ = np.histogram(np.clip(b, -0.8 + 1e-9, 0.8 - 1e-9), bins=edges)
    for lo, c in zip(edges[:-1], h):
        print(f"[{lo*1000:+5.0f},{(lo+0.1)*1000:+5.0f}) ms {c:4d} {'#'*int(round(c*60/max(h.max(),1)))}")


print(f"audio {len(x)/SR:.1f}s, frames {nf}, words {len(W)}")
bs, be = measure("start", 15), measure("end", 15)
report("bias_start (thr +15 dB)", bs)
report("bias_end (thr +15 dB)", be)
print("\n== sensitivity (median, ms; measured n)")
for thr in (10, 15, 20):
    s, e = measure("start", thr), measure("end", thr)
    print(f"thr +{thr} dB: bias_start median={np.median([r[1] for r in s])*1000:.0f} (n={len(s)})  "
          f"bias_end median={np.median([r[1] for r in e])*1000:.0f} (n={len(e)})")

# Supplementary (not in the spec): drop detections hugging the search-window edge (>= 0.1 s from
# the lower bound max(start-0.8, prev_end) for onsets / from the upper bound min(end+0.8, next_start)
# for offsets), which are typically sound already present in the gap (breath, previous-word tail, noise).
print("\n== supplementary: interior detections only (thr +15 dB)")
bs_i = [r for r in bs if (W[r[0]]["start"] - r[1]) - max(W[r[0]]["start"] - 0.8, W[r[0]-1]["end"]) >= 0.1]
be_i = [r for r in be if min(W[r[0]]["end"] + 0.8, W[r[0]+1]["start"]) - (W[r[0]]["end"] - r[1]) >= 0.1]
for nm, rr in (("bias_start", bs_i), ("bias_end", be_i)):
    b = np.array([r[1] for r in rr])
    print(f"{nm}: n={len(b)} median={np.median(b)*1000:.0f} p25={np.percentile(b,25)*1000:.0f} p75={np.percentile(b,75)*1000:.0f} mean={b.mean()*1000:.0f}")

print("\n== sanity profiles (seed 1, 5 random measured start candidates; dB per 50 ms, start-1.0..start+0.5)")
rnd = random.Random(1)
for i, bias in rnd.sample(bs, 5):
    w = W[i]; o = w["start"] - bias
    print(f"\nword={w['word'].strip()!r} whisper_start={w['start']:.3f} prev_end={W[i-1]['end']:.3f} onset={o:.3f} bias={bias*1000:+.0f} ms")
    for t in np.arange(w["start"] - 1.0, w["start"] + 0.5, 0.05):
        f = fr(t, t + 0.05 - 1e-9)
        v = db[f].mean() if len(f) else float("nan")
        mark = ""
        if t <= w["start"] < t + 0.05: mark += " <-whisper_start"
        if t <= o < t + 0.05: mark += " <-onset"
        if t <= W[i-1]["end"] < t + 0.05: mark += " <-prev_end"
        print(f"{t-w['start']:+.2f}s {v:6.1f} dB {'#'*max(0,int((v+80)/1.5))}{mark}")
