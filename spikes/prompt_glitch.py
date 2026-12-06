import json, re, sqlite3, subprocess, time
import httpx
from app import translate as T
from app.config import GEMINI_BASE_URL

s = json.load(open("data/settings.json"))
KEY, MODEL = s["api_key"], s["model"]
db = sqlite3.connect("file:data/app.db?mode=ro", uri=True)
V = "OPZCQk8jF-I"
def txt(i):
    r = db.execute("select text from sentences where video_id=? and idx=?", (V, i)).fetchone()
    return r[0]

old = subprocess.check_output(["git", "show", "6a965c9:app/translate.py"], text=True)
ns = {}
exec(old.split("class LlmError")[0].split("import httpx")[1], ns)
OLD_PROMPT = ns["SYSTEM_PROMPT"]
FILL = "filler words (like, you know, I mean, kind of, sort of)"
assert FILL in T.DEFAULT_PROMPT
G2_PROMPT = T.DEFAULT_PROMPT.replace(FILL, 'filler words (for example "like" used as a filler, "you know", "I mean")')

def call(messages, temperature=None):
    body = {"model": MODEL, "messages": messages}
    if temperature is not None:
        body["temperature"] = temperature
    r = httpx.post(GEMINI_BASE_URL.rstrip("/") + "/chat/completions",
                   headers={"Authorization": f"Bearer {KEY}"}, json=body, timeout=30.0)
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
    return ("GLITCH", why) if why else ("OK", [])

def run(name, idx, prompt, temp=None):
    msgs = T.build_messages(prompt, [txt(i) for i in range(idx-3, idx)] if idx > 5 else [txt(i) for i in range(2, 5)],
                            txt(idx), [txt(i) for i in range(idx+1, idx+4)] if idx > 5 else [txt(i) for i in range(6, 9)])
    outs, errs = [], 0
    for n in range(6):
        if n or outs or errs: time.sleep(1.5)
        o = None
        for attempt in range(2):
            try:
                o = call(msgs, temp); break
            except T.QuotaExceeded:
                time.sleep(60)
            except Exception as e:
                errs += 1; o = f"<ERROR {type(e).__name__}: {e}>"; break
        else:
            errs += 1; o = "<ERROR QuotaExceeded after retry>"
        if o.startswith("<ERROR"): outs.append((o, "ERROR", [])); continue
        c, w = classify(o); outs.append((o, c, w))
    return msgs, outs, errs

lines = [f"# Prompt glitch spike\n\nModel: {MODEL}\n"]
total_err = 0
plan = [
 ("G0 idx76 DEFAULT_PROMPT", 76, T.DEFAULT_PROMPT, None),
 ("G1 idx76 DEFAULT_PROMPT temperature=0", 76, T.DEFAULT_PROMPT, 0),
 ("G2 idx76 filler wording change", 76, G2_PROMPT, None),
 ("G3 idx76 old baseline prompt", 76, OLD_PROMPT, None),
 ("G0 idx5 DEFAULT_PROMPT (control)", 5, T.DEFAULT_PROMPT, None),
]
for name, idx, p, t in plan:
    msgs, outs, errs = run(name, idx, p, t)
    total_err += errs
    g = sum(1 for o in outs if o[1] == "GLITCH")
    lines.append(f"## {name}\n\nTarget: {txt(idx)}\n\nGLITCH {g}/6, errors {errs}\n")
    for i, (o, c, w) in enumerate(outs, 1):
        lines.append(f"{i}. [{c}{' ' + ','.join(w) if w else ''}] {o}")
    lines.append("")
    print("\n".join(lines[-(len(outs)+4):]), flush=True)
lines.append(f"Total errors: {total_err}")
open("data/spike/prompt_glitch/results.md", "w").write("\n".join(lines) + "\n")
