import os, re, json, time, base64, wave, requests
OUT = "out"
UA = {"User-Agent": "free-video-pipeline/2.0 (https://github.com/o0Fara0o/free-video-pipeline; fara.drive.01@gmail.com)"}
GEN = "https://generativelanguage.googleapis.com/v1beta"
SR = 24000
_lf = None


def logfile(p):
    global _lf; _lf = p; os.makedirs(os.path.dirname(p), exist_ok=True)


def log(m):
    m = re.sub(r"(AIza|AQ\.)[0-9A-Za-z_\-\.]{20,}", "[KEY]", str(m)); print(m, flush=True)
    if _lf: open(_lf, "a").write(m + "\n")


def keys():
    return [k.strip() for k in re.split(r"[\n,\s]+", os.getenv("GEMINI_API_KEYS", "")) if k.strip()]


def gpost(key, model, body, timeout=240):
    return requests.post(f"{GEN}/models/{model}:generateContent", json=body, timeout=timeout,
                         headers={"x-goog-api-key": key, "Content-Type": "application/json"})


def list_models(key):
    try:
        r = requests.get(f"{GEN}/models?pageSize=200", headers={"x-goog-api-key": key}, timeout=30)
        return r.json().get("models", []) if r.status_code == 200 else None
    except Exception:
        return None


def valid_keys(ks):
    out = []
    for i, k in enumerate(ks):
        ok = list_models(k) is not None; log(f"key#{i}: {'valid' if ok else 'INVALID'}")
        if ok: out.append(k)
    return out


def _ver(n):
    m = re.search(r"gemini-(\d+(?:\.\d+)?)", n); return float(m.group(1)) if m else 0.0


def pick_models(models, kind):
    c = [m["name"].split("/")[-1] for m in models if "generateContent" in m.get("supportedGenerationMethods", [])]
    bad = ("tts", "live", "embedding", "audio", "robotics", "computer", "native", "learnlm", "gemma", "deep-research")
    if kind == "text": c = [n for n in c if "flash" in n and "image" not in n and not any(b in n for b in bad)]
    else: c = [n for n in c if "image" in n and not any(b in n for b in ("tts", "live"))]
    return sorted(c, key=lambda n: (_ver(n), "lite" not in n, "preview" not in n), reverse=True)


def pcm_to_wav(pcm, path):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm)


def tts(text, style, ks, path, voice=None):
    """Gemini 3.8 Flash TTS ONLY. Rotates across keys on quota errors."""
    import numpy as np
    voice = voice or os.getenv("TTS_VOICE", "Puck"); model = "gemini-3.8-flash-tts"
    if os.getenv("FAKE_TTS") == "1":
        n = int(SR * max(2.0, len(text) / 14.0)); t = np.arange(n) / SR
        pcm_to_wav((np.sin(2 * np.pi * 220 * t) * 4000 * (np.sin(2 * np.pi * 3 * t) > 0)).astype(np.int16).tobytes(), path); return
    bodies = [
        {"contents": [{"role": "user", "parts": [{"text": text, "speechMetadata": {"style": style}}]}],
         "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"voice": voice}}}},
        {"contents": [{"role": "user", "parts": [{"text": text, "speech_metadata": {"style": style}}]}],
         "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}]
    bi = 0
    for attempt in range(10):
        k = ks[attempt % len(ks)]
        try: r = gpost(k, model, bodies[bi])
        except Exception as e: log(f"TTS net error {e}"); time.sleep(5); continue
        if r.status_code == 200:
            try:
                parts = r.json()["candidates"][0]["content"]["parts"]
                inl = next(p for p in parts if "inlineData" in p or "inline_data" in p)
                d = inl.get("inlineData") or inl.get("inline_data"); raw = base64.b64decode(d["data"])
                if raw[:4] == b"RIFF": open(path, "wb").write(raw)
                else: pcm_to_wav(raw, path)
                log(f"TTS ok (key idx {attempt % len(ks)}, schema {bi}, {len(raw)} bytes)"); return
            except Exception as e:
                log(f"TTS parse error {e}: {r.text[:200]}")
        else:
            log(f"TTS HTTP {r.status_code}: {r.text[:160].replace(chr(10), ' ')}")
            if r.status_code == 400 and bi == 0: bi = 1; continue
        time.sleep(4 if len(ks) > 1 else 30)
    raise RuntimeError("Gemini 3.8 TTS failed on all keys")
