import re, time, sqlite3, json
import httpx
from app import translate as T
from app.config import GEMINI_BASE_URL

s = json.load(open("data/settings.json"))
KEY, MODEL = s["api_key"], s["model"]
db = sqlite3.connect("file:data/app.db?mode=ro", uri=True)
V = "OPZCQk8jF-I"
rows = dict(db.execute("select idx,text from sentences where video_id=?", (V,)).fetchall())
FILL = "filler words (like, you know, I mean, kind of, sort of)"
NEW = 'filler words (for example "like" used as a filler, "you know", "I mean")'
assert FILL in T.DEFAULT_PROMPT
P2 = T.DEFAULT_PROMPT.replace(FILL, NEW)

def call(messages):
    r = httpx.post(GEMINI_BASE_URL.rstrip("/") + "/chat/completions",
                   headers={"Authorization": f"Bearer {KEY}"},
                   json={"model": MODEL, "messages": messages}, timeout=30.0)
    if r.status_code == 429: raise T.QuotaExceeded("quota")
    if r.status_code != 200: raise T.LlmError(f"HTTP {r.status_code}")
    return r.json()["choices"][0]["message"]["content"].strip()

OKCH = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef\u2014\u2018-\u201d\u2026\u00b7A-Za-z0-9\s!-/:-@\[-`{-~]")
def classify(o):
    why = []
    if re.search(r"簡(?!直)", o): why.append("簡")
    if re.search(r"[\u4e00-\u9fff] [\u4e00-\u9fff]", o): why.append("space")
    bad = [c for c in o if not OKCH.match(c)]
    if bad: why.append("badchar:" + "".join(bad))
    if why: return "GLITCH", why
    if "某程度" in o: return "MINOR", ["某程度"]
    return "OK", []

lines = [f"# P2 evaluation (N=3)\n\nModel: {MODEL}\n"]
cnt = {"GLITCH": 0, "MINOR": 0, "OK": 0, "ERROR": 0}
first = True
for idx in (3, 5, 74, 75, 76, 79, 84, 85):
    prev = [rows[i] for i in range(max(0, idx-3), idx)]
    foll = [rows[i] for i in range(idx+1, idx+4) if i in rows]
    msgs = T.build_messages(P2, prev, rows[idx], foll)
    lines.append(f"## idx {idx}\n\nTarget: {rows[idx]}\n")
    for n in range(1, 4):
        if not first: time.sleep(1.5)
        first = False
        o = None
        for attempt in range(2):
            try: o = call(msgs); break
            except T.QuotaExceeded:
                if attempt == 0: time.sleep(60)
                else: o = "<ERROR QuotaExceeded after retry>"
            except Exception as e:
                o = f"<ERROR {type(e).__name__}: {e}>"; break
        if o.startswith("<ERROR"): c, w = "ERROR", []
        else: c, w = classify(o)
        cnt[c] += 1
        lines.append(f"{n}. [{c}{' ' + ','.join(w) if w else ''}] {o}")
    lines.append("")
lines.append(f"Counts: {cnt}")
out = "\n".join(lines) + "\n"
open("data/spike/prompt_glitch/p2_results.md", "w").write(out)
print(out)
