"""WORKER: narration for one slide with Gemini 3.8 Flash TTS (own key rotation start)."""
import sys, json, os
from common import *
i = int(sys.argv[1]); d = f"out/tts/s{i}"; os.makedirs(d, exist_ok=True); logfile(f"{d}/tts.log")
sl = json.load(open("out/episode.json"))["slides"][i]
ks = valid_keys(keys()) if os.getenv("FAKE_TTS") != "1" else ["x"]
if not ks: raise SystemExit("no valid Gemini keys")
o = i % len(ks); tts(sl["speech"], sl["style"], ks[o:] + ks[:o], f"{d}/s{i}.wav")
