import json, statistics, sys
P = sys.argv[1] if len(sys.argv) > 1 else "data/spike/OPZCQk8jF-I/whisper_large-v3.json"
d = json.load(open(P))
words = [w for s in d["segments"] for w in s["words"]]
sents, cur = [], []
for w in words:
    cur.append(w)
    if w["word"].strip().endswith((".", "?", "!")):
        sents.append(cur); cur = []
if cur: sents.append(cur)
def pct(v, p):
    v = sorted(v); k = (len(v)-1)*p/100; f = int(k); c = min(f+1, len(v)-1)
    return v[f] + (v[c]-v[f])*(k-f)
durs = [s[-1]["end"]-s[0]["start"] for s in sents]
gaps = [sents[i+1][0]["start"]-sents[i][-1]["end"] for i in range(len(sents)-1)]
print(f"total words: {len(words)}")
print(f"total sentences: {len(sents)}")
print(f"sentence duration s: min={min(durs):.2f} median={statistics.median(durs):.2f} p95={pct(durs,95):.2f} max={max(durs):.2f}")
print("5 longest sentences:")
for i in sorted(range(len(sents)), key=lambda i: -durs[i])[:5]:
    t = "".join(w["word"] for w in sents[i]).strip()
    print(f"  start={sents[i][0]['start']:.2f}s dur={durs[i]:.2f}s nwords={len(sents[i])}: {t[:200]}")
print(f"sentences > 30 s: {sum(x>30 for x in durs)}")
print(f"gaps s: min={min(gaps):.2f} median={statistics.median(gaps):.2f} count<0.5s={sum(g<0.5 for g in gaps)} of {len(gaps)}")
print(f"last word end: {words[-1]['end']:.2f}s")

PUNCT = set(".?!,")
nop = [not any(c in PUNCT for c in s["text"]) for s in d["segments"]]
print(f"segments: {len(nop)}; segments with no . ? ! , : {sum(nop)}")
best = (0, None, 0.0); i = 0; segs = d["segments"]
while i < len(segs):
    if nop[i]:
        j = i
        while j + 1 < len(segs) and nop[j + 1]: j += 1
        if j - i + 1 > best[0]: best = (j - i + 1, segs[i]["start"], segs[j]["end"] - segs[i]["start"])
        i = j + 1
    else: i += 1
print(f"longest run of no-punct segments: {best[0]} segs, start={best[1]}s, length={best[2]:.2f}s" if best[1] is not None else "no no-punct segments")
