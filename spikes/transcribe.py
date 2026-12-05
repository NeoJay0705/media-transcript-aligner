import json, time, sys, argparse
from faster_whisper import WhisperModel

AUDIO = "data/spike/OPZCQk8jF-I/OPZCQk8jF-I.m4a"
ap = argparse.ArgumentParser()
ap.add_argument("--no-condition", action="store_true", help="condition_on_previous_text=False")
ap.add_argument("--out", default="data/spike/OPZCQk8jF-I/whisper_large-v3.json")
ap.add_argument("--initial-prompt", default=None, help="initial_prompt text")
args = ap.parse_args()
OUT = args.out

t0 = time.time()
model = WhisperModel("large-v3", device="cuda", compute_type="float16")
t1 = time.time()
print(f"model load: {t1-t0:.1f}s", flush=True)

segments, info = model.transcribe(AUDIO, language="en", word_timestamps=True, vad_filter=True,
                                  condition_on_previous_text=not args.no_condition,
                                  initial_prompt=args.initial_prompt)
out = []
for s in segments:
    out.append({"id": s.id, "start": s.start, "end": s.end, "text": s.text,
                "words": [{"word": w.word, "start": w.start, "end": w.end, "probability": w.probability} for w in (s.words or [])]})
    if len(out) % 50 == 0:
        print(f"  {len(out)} segments, at {s.end:.0f}s, elapsed {time.time()-t1:.0f}s", flush=True)
t2 = time.time()
print(f"transcription: {t2-t1:.1f}s (audio duration {info.duration:.1f}s, language {info.language} p={info.language_probability:.2f})")
with open(OUT, "w") as f:
    json.dump({"info": {"duration": info.duration, "language": info.language}, "segments": out}, f, ensure_ascii=False)
print(f"wrote {OUT}: {len(out)} segments")
