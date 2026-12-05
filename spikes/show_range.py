import json, sys
P, a, b = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
d = json.load(open(P))
for s in d["segments"]:
    if s["end"] >= a and s["start"] <= b:
        print(f"[{s['start']:.2f}-{s['end']:.2f}]{''.join(w['word'] for w in s['words']) if s['words'] else s['text']}")
