"""Throw-away A/B of translation prompts. Never prints the key."""
import json, sqlite3, time
from pathlib import Path
from app import translate as T
from app.config import GEMINI_BASE_URL

VID = "OPZCQk8jF-I"
IDXS = [3, 5, 74, 75, 76, 77, 79, 84, 85]
V1 = ("You are a professional subtitle translator. Translate the TARGET sentence from an English spoken interview into Traditional Chinese as used in Taiwan (繁體中文，台灣用語). The text is an automatic speech-recognition transcript: it contains filler words (like, you know, I mean, kind of, sort of), false starts and repetitions, and its punctuation and sentence boundaries may be wrong. Translate the meaning into natural, fluent spoken Taiwanese Mandarin, as a skilled subtitle translator would. Omit filler words and false starts. Avoid translationese such as 從某種意義上說 or 簡直就像是. Use the CONTEXT to work out who or what vague words such as people, they, it or this refer to. Translate metaphors and idioms with a natural Chinese expression that keeps the speaker's meaning instead of translating word by word. Use the CONTEXT only to understand the meaning; do not translate it. Output only the translation of the TARGET sentence, with no quotes, notes, or explanations.")
V2 = V1.replace("the CONTEXT", "the PREVIOUS CONTEXT and FOLLOWING CONTEXT")
assert V1.count("the CONTEXT") == 2 and V2.count("the PREVIOUS CONTEXT and FOLLOWING CONTEXT") == 2

cfg = json.load(open("data/settings.json"))
key, model = cfg["api_key"], cfg["model"]
db = sqlite3.connect("file:data/app.db?mode=ro", uri=True)
def text(i):
    r = db.execute("select text from sentences where video_id=? and idx=?", (VID, i)).fetchone()
    return r[0] if r else None

def msgs(i):
    tgt = text(i)
    prev = [t for t in (text(j) for j in range(max(0, i - 3), i)) if t is not None]
    nxt = [t for t in (text(j) for j in (i + 1, i + 2)) if t is not None]
    p = "\n".join(prev) if prev else "(none)"
    n = "\n".join(nxt) if nxt else "(none)"
    v0 = T.build_messages(prev, tgt)
    v1 = [{"role": "system", "content": V1}, v0[1]]
    v2 = [{"role": "system", "content": V2},
          {"role": "user", "content": f"PREVIOUS CONTEXT:\n{p}\n\nTARGET:\n{tgt}\n\nFOLLOWING CONTEXT:\n{n}"}]
    return tgt, {"V0": v0, "V1": v1, "V2": v2}

def call(m):
    t0 = time.time()
    for attempt in (0, 1):
        try:
            out = T.translate(key, model, m, GEMINI_BASE_URL, timeout=60.0)
            return out, time.time() - t0
        except T.QuotaExceeded as e:
            if attempt == 0:
                time.sleep(30); continue
            return f"ERROR: {type(e).__name__}", time.time() - t0
        except Exception as e:
            return f"ERROR: {type(e).__name__}", time.time() - t0

lines = [f"# Prompt A/B (model: {model})\n"]
ok = err = 0
for i in IDXS:
    tgt, ms = msgs(i)
    if i == 5:
        Path("data/spike/prompt_ab/messages_idx5.json").write_text(json.dumps(ms, ensure_ascii=False, indent=2))
    lines.append(f"## idx {i}\n\n**EN:** {tgt}\n")
    for v, m in ms.items():
        out, dt = call(m)
        if out.startswith("ERROR:"): err += 1
        else: ok += 1
        lines.append(f"- **{v}** ({dt:.1f}s): {out}")
        time.sleep(1)
    lines.append("")
lines.append(f"\nModel: {model}; successes: {ok}; errors: {err}")
Path("data/spike/prompt_ab/results.md").write_text("\n".join(lines))
print(ok, err)
