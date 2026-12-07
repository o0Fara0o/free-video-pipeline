"""MANAGER step: writes today's episode (Gemini text model) or falls back to the curated episode."""
import os, json, re, sys, datetime
from common import *
logfile("out/logs/plan.log")
PAL = [((255, 94, 98), (255, 153, 102)), ((255, 193, 7), (255, 111, 0)), ((106, 17, 203), (37, 117, 252)),
       ((171, 71, 188), (255, 112, 67)), ((251, 160, 30), (67, 160, 71)), ((0, 150, 136), (0, 188, 212)), ((255, 94, 98), (106, 17, 203))]
hist = json.load(open("history.json")) if os.path.exists("history.json") else []
avoid = [h.get("topic", "") for h in hist][-40:]
PROMPT = f"""You write a daily 55-second vertical Persian (Farsi) short video: "5 surprising true facts".
Return ONLY JSON: {{"topic": "english theme", "yt_title": "Persian title <=80 chars with a hook, no hashtags",
"yt_description": "Persian 2-3 short lines", "tags": ["8 persian/english tags"], "slides": [7 objects]}}.
Slides: #0 hook, #1-#5 one fact each, #6 call-to-action outro. Each slide object keys:
"kind" (hook|fact|outro), "badge" (hook "!", facts "۱".."۵" Persian digits, outro "؟"), "title" (Persian, <=26 chars),
"speech" (spoken Persian, casual friendly Tehrani colloquial, <=24 words, numbers written as words, fact slides start with the number word),
"style" (English acting direction e.g. 'Amazed and playful, friendly Tehrani accent, fast pace'),
"image_prompt" (English, vivid, colorful illustration/photo description of the fact, no text in image),
"shots" (list of 4 objects {{"q": "specific concrete English photo search, 2-5 words, like honeycomb close up", "p": "English image-generation prompt for a DIFFERENT striking composition of the same subject"}}), "wiki_query" (EXACT existing English Wikipedia article title of the main subject, e.g. "Honey", "Octopus", "Antikythera mechanism"; "" for hook and outro slides), "nasa_query" (English, only for space facts, else "").
Pick ONLY facts whose main subject is a concrete, photogenic thing people can picture (animal, place, landmark, object, planet, food, body part under a microscope), never abstract concepts. Facts MUST be well-established and true (no myths). Include at least one fact connected to Iran or Persian culture.
Avoid these past topics: {avoid}. Today's date: {datetime.date.today()} (use it to vary the theme)."""


def llm():
    ks = valid_keys(keys())
    if not ks: raise RuntimeError("no valid Gemini keys")
    models = pick_models(list_models(ks[0]) or [], "text"); log(f"text model candidates: {models[:4]}")
    for m in models[:3]:
        for k in ks[:3]:
            r = gpost(k, m, {"contents": [{"role": "user", "parts": [{"text": PROMPT}]}],
                             "generationConfig": {"responseMimeType": "application/json", "temperature": 1.0}}, 120)
            if r.status_code != 200: log(f"{m}: HTTP {r.status_code} {r.text[:150]}"); continue
            txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            ep = json.loads(re.sub(r"^```(?:json)?|```$", "", txt.strip()).strip())
            assert len(ep["slides"]) == 7 and all(s.get("speech") and s.get("title") for s in ep["slides"])
            log(f"LLM episode ok via {m}: {ep.get('topic')}"); return ep
    raise RuntimeError("LLM planning failed")


try:
    ep = llm(); ep["source"] = "llm"
except Exception as e:
    log(f"LLM planning failed ({e}); using curated fallback"); ep = json.load(open("episodes/ep001.json")); ep["source"] = "fallback"
for i, s in enumerate(ep["slides"]):
    s["c"] = PAL[i % 7]; s.setdefault("wiki_query", ""); s.setdefault("nasa_query", ""); s.setdefault("image_prompt", s["title"]); s.setdefault("shots", [])
json.dump(ep, open("out/episode.json", "w"), ensure_ascii=False, indent=1)
open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a").write("slides=" + json.dumps(list(range(7))) + "\n")
log(f"episode: {ep.get('topic')} | {ep['yt_title']}")
