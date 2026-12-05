import json, re, time, sys, torch
IN = "data/spike/OPZCQk8jF-I/whisper_large-v3.json"
OUT = "data/spike/OPZCQk8jF-I/whisper_large-v3_repunct.json"
from deepmultilingualpunctuation import PunctuationModel

t0 = time.time()
model = PunctuationModel()  # oliverguhr/fullstop-punctuation-multilang-large
print("model device:", next(model.pipe.model.parameters()).device, f"load {time.time()-t0:.1f}s", flush=True)

d = json.load(open(IN))
words = [w for s in d["segments"] for w in s["words"]]

def clean(tok):
    t = re.sub(r"^[^\w]+|[^\w]+$", "", tok.strip()).lower()   # strip edge punctuation, lowercase
    t = re.sub(r"\s+", "_", t)
    return t if t else "x"   # pure-punctuation token: placeholder so word count stays 1:1

inp = [clean(w["word"]) for w in words]
t1 = time.time()
tagged = model.predict(inp)
t2 = time.time()
assert len(tagged) == len(words)
KEEP = {".", ",", "?", ":"}   # labels: 0 . , ? - :   ('-' dropped)
k = 0
segs = []
for s in d["segments"]:
    nw = []
    for w in s["words"]:
        lab = tagged[k][1]; k += 1
        base = re.sub(r"[.,?!:;]+$", "", w["word"].rstrip())  # keep original casing/leading space, drop old trailing punct
        nw.append({**w, "word": base + (lab if lab in KEEP else "")})
    segs.append({**s, "text": "".join(w["word"] for w in nw), "words": nw})
out_words = sum(len(s["words"]) for s in segs)
json.dump({"info": d["info"], "segments": segs}, open(OUT, "w"), ensure_ascii=False)
print(f"input words: {len(words)}  output words: {out_words}  match={len(words)==out_words}")
ts = [(a["start"], a["end"]) for a in words]; to = [(a["start"], a["end"]) for s in segs for a in s["words"]]
print("timestamps identical:", ts == to)
print(f"predict time: {t2-t1:.1f}s, wall-clock total (incl. model load, json): {time.time()-t0:.1f}s")
