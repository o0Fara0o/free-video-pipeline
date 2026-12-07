"""WORKER v3: gather many candidates (web + AI) for one slide -> Gemini Vision judge -> keep only the most relevant 3-4."""
import sys, os, re, json, base64, io, shutil, subprocess, html, time, random, requests
from urllib.parse import quote
from PIL import Image
from common import *
i = int(sys.argv[1]); D = f"out/media/s{i}"; C = f"out/cand/s{i}"
for p in (D, C): os.makedirs(p, exist_ok=True)
logfile(f"{D}/media.log")
sl = json.load(open("out/episode.json"))["slides"][i]
if sl.get("kind") != "fact": log("hook/outro: visuals come from the fact slides"); sys.exit(0)
shots = [s for s in sl.get("shots", []) if s.get("q") or s.get("p")] or [{"q": sl.get("wiki_query", ""), "p": sl.get("image_prompt", "")}]
S = requests.Session(); S.headers.update(UA); CAND = []; cnt = [0]


def newpath(src, ext="jpg"): cnt[0] += 1; return f"{C}/{cnt[0]:02d}_{src}.{ext}"
def add(path, kind, src, credit): CAND.append(dict(path=path, kind=kind, src=src, credit=credit))


def dl(url, path, maxmb=12):
    r = S.get(url, timeout=60, stream=True); r.raise_for_status(); n = 0
    with open(path, "wb") as f:
        for ch in r.iter_content(1 << 16):
            n += len(ch); f.write(ch)
            if n > maxmb << 20: raise RuntimeError("too big")
    Image.open(path).verify(); return path


def okimg(path):
    try: w, h = Image.open(path).size; return w >= 600 and h >= 600
    except Exception: return False


def lic_check(fname):
    r = S.get("https://commons.wikimedia.org/w/api.php", params=dict(action="query", titles="File:" + fname, prop="imageinfo", iiprop="extmetadata", format="json"), timeout=30).json()
    pg = next(iter(r.get("query", {}).get("pages", {}).values()), {}); md = (pg.get("imageinfo") or [{}])[0].get("extmetadata", {})
    lic = md.get("LicenseShortName", {}).get("value", ""); art = html.unescape(re.sub(r"<[^>]+>", "", md.get("Artist", {}).get("value", "unknown")))[:60]
    return (bool(re.search(r"CC0|Public domain|PD|CC BY", lic)) and not re.search(r"NC|ND", lic)), f"{fname} - {art} ({lic}) via Wikimedia"


def resolve(q):
    try:
        r = S.get("https://en.wikipedia.org/w/api.php", params=dict(action="query", titles=q, redirects=1, format="json"), timeout=20).json()
        if "-1" not in r["query"]["pages"]: return q
        o = S.get("https://en.wikipedia.org/w/api.php", params=dict(action="opensearch", search=q, limit=1, format="json"), timeout=20).json()
        if o[1]: return o[1][0]
        o = S.get("https://en.wikipedia.org/w/api.php", params=dict(action="query", list="search", srsearch=q, srlimit=1, format="json"), timeout=20).json()
        return o["query"]["search"][0]["title"] if o["query"]["search"] else q
    except Exception: return q


def wikipedia(q, want=4):
    q = resolve(q); api = "https://en.wikipedia.org/w/api.php"; n = 0; seen = set()
    def one(name, url):
        nonlocal n
        if name in seen: return
        seen.add(name)
        try:
            ok, cr = lic_check(name)
            if not ok: return
            p = dl(url, newpath("wp")); 
            if okimg(p): add(p, "img", "wp", cr); n += 1
        except Exception as e: log(f"wikipedia skip {name}: {e}")
    r = S.get(api, timeout=30, params=dict(action="query", titles=q, redirects=1, prop="pageimages|images", piprop="name|thumbnail", pithumbsize=1600, imlimit=40, format="json")).json()
    pg = next(iter(r.get("query", {}).get("pages", {}).values()), {}); th = pg.get("thumbnail")
    if th and re.search(r"\.(jpe?g|png)$", pg.get("pageimage", ""), re.I): one(pg["pageimage"], th["source"])
    for im in pg.get("images", []):
        name = im["title"].replace("File:", "")
        if n >= want: break
        if re.search(r"\.jpe?g$", name, re.I) and not re.search(r"icon|logo|flag|symbol|map|commons|wiki|stub|edit|question|diagram|chart|scheme", name, re.I):
            one(name, f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(name)}?width=1400")
    log(f"wikipedia '{q}': {n}")


def commons(q, want=2):
    p = dict(action="query", generator="search", gsrsearch=f"{q} filetype:bitmap", gsrnamespace=6, gsrlimit=12, prop="imageinfo", iiprop="url|size|mime|extmetadata", iiurlwidth=1600, format="json")
    r = S.get("https://commons.wikimedia.org/w/api.php", params=p, timeout=30).json(); n = 0
    for pg in sorted(r.get("query", {}).get("pages", {}).values(), key=lambda x: x.get("index", 99)):
        ii = (pg.get("imageinfo") or [{}])[0]; md = ii.get("extmetadata", {}); lic = md.get("LicenseShortName", {}).get("value", "")
        if not re.search(r"CC0|Public domain|PD|CC BY", lic) or re.search(r"NC|ND", lic) or ii.get("mime") not in ("image/jpeg", "image/png") or ii.get("width", 0) < 900: continue
        if re.search(r"diagram|chart|map|logo|scheme|plate|book|page", pg["title"], re.I): continue
        try:
            path = dl(ii.get("thumburl") or ii["url"], newpath("cm"))
            if okimg(path): add(path, "img", "cm", f"{pg['title'].replace('File:', '')} - {html.unescape(re.sub(r'<[^>]+>', '', md.get('Artist', {}).get('value', 'unknown')))[:50]} ({lic}) via Wikimedia"); n += 1
        except Exception as e: log(f"commons skip: {e}")
        if n >= want: break
    log(f"commons '{q}': {n}")


def openverse(q, want=3):
    r = S.get("https://api.openverse.org/v1/images/", params=dict(q=q, license_type="commercial", page_size=10, mature="false", category="photograph"), timeout=30)
    if r.status_code != 200: log(f"openverse HTTP {r.status_code}"); return
    n = 0
    for it in r.json().get("results", []):
        if it.get("license") not in ("cc0", "pdm", "by", "by-sa") or (it.get("width") or 0) < 800: continue
        try:
            path = dl(it["url"], newpath("ov"))
            if okimg(path): add(path, "img", "ov", f"{(it.get('title') or '')[:50]} - {it.get('creator') or 'unknown'} (CC {it['license'].upper()}) via Openverse"); n += 1
        except Exception as e: log(f"openverse skip: {str(e)[:60]}")
        if n >= want: break
    log(f"openverse '{q}': {n}")


def clip(url, out, dur=4.0):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-user_agent", UA["User-Agent"], "-ss", "1", "-t", str(dur), "-i", url, "-an", "-vf",
                    "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,fps=30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", out], timeout=120, check=True)
    if os.path.getsize(out) < 20000: raise RuntimeError("empty clip")


def nasa(q, want=2):
    for kind in ("image", "video"):
        r = S.get("https://images-api.nasa.gov/search", params={"q": q, "media_type": kind}, timeout=30).json(); n = 0
        for it in r.get("collection", {}).get("items", [])[:8]:
            try:
                urls = S.get(it["href"], timeout=30).json(); pick = None
                for suf in (("~large.jpg", "~medium.jpg") if kind == "image" else ("~mobile.mp4", "~small.mp4")):
                    pick = next((u for u in urls if u.endswith(suf)), None)
                    if pick: break
                if not pick: continue
                pick = pick.replace("http://", "https://"); cr = f"{it['data'][0].get('title', 'NASA')[:60]} - NASA (public domain)"
                if kind == "image": p = dl(pick, newpath("nasa")); add(p, "img", "nasa", cr)
                else: p = newpath("nasav", "mp4"); clip(pick, p); add(p, "clip", "nasa", cr)
                n += 1
            except Exception as e: log(f"nasa skip: {str(e)[:60]}")
            if n >= (want if kind == "image" else 1): break


def pexels(q):
    k = os.getenv("PEXELS_API_KEY")
    if not k: return
    r = S.get("https://api.pexels.com/videos/search", headers={"Authorization": k}, params={"query": q, "orientation": "portrait", "per_page": 4}, timeout=30).json(); n = 0
    for v in r.get("videos", []):
        f = sorted([x for x in v["video_files"] if x["file_type"] == "video/mp4" and x["width"] <= 1100], key=lambda x: -x["width"])
        if not f: continue
        try: p = newpath("pex", "mp4"); clip(f[0]["link"], p); add(p, "clip", "pex", f"Video by {v['user']['name']} on Pexels"); n += 1
        except Exception as e: log(f"pexels skip: {str(e)[:60]}")
        if n >= 2: break
    r = S.get("https://api.pexels.com/v1/search", headers={"Authorization": k}, params={"query": q, "orientation": "portrait", "per_page": 4}, timeout=30).json()
    for ph in r.get("photos", [])[:3]:
        try: p = dl(ph["src"]["large2x"], newpath("pexp")); add(p, "img", "pex", f"Photo by {ph['photographer']} on Pexels")
        except Exception as e: log(f"pexels photo skip: {str(e)[:60]}")


def pixabay(q):
    k = os.getenv("PIXABAY_API_KEY")
    if not k: return
    r = S.get("https://pixabay.com/api/", params=dict(key=k, q=q, image_type="photo", orientation="vertical", per_page=5, safesearch="true"), timeout=30).json()
    for h in r.get("hits", [])[:3]:
        try: p = dl(h["largeImageURL"], newpath("pix")); add(p, "img", "pix", f"Image by {h['user']} on Pixabay")
        except Exception as e: log(f"pixabay skip: {str(e)[:60]}")


# ---- AI generation (best effort, every result must still pass the judge)
def pollinations(prompt):
    for attempt in range(2):
        try: r = S.get("https://image.pollinations.ai/prompt/" + quote(prompt), params=dict(width=768, height=1344, model="flux", nologo="true", seed=random.randint(1, 10 ** 6)), timeout=150)
        except Exception as e: log(f"pollinations net error {str(e)[:60]}"); return
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
            p = newpath("pol"); open(p, "wb").write(r.content)
            if okimg(p): add(p, "img", "ai", "AI-generated image (Pollinations FLUX)"); log("pollinations ok"); return
        log(f"pollinations HTTP {r.status_code}"); time.sleep(16)


def openrouter(prompt):
    ks = [k for k in re.split(r"[\n,\s]+", os.getenv("OPENROUTER_KEYS", "")) if k]
    if not ks: return
    for k in ks[i % len(ks):][:2]:
        H = {"Authorization": "Bearer " + k}
        try:
            ms = requests.get("https://openrouter.ai/api/v1/models", headers=H, timeout=30).json().get("data", [])
            free = [m["id"] for m in ms if "image" in (m.get("architecture", {}).get("output_modalities") or []) and all(float(v or 0) == 0 for v in (m.get("pricing") or {}).values() if isinstance(v, (str, int, float)))]
            log(f"openrouter free image models: {free[:4]}")
            for m in free[:2]:
                r = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=H, timeout=150, json={"model": m, "modalities": ["image", "text"], "messages": [{"role": "user", "content": prompt}]})
                if r.status_code != 200: log(f"openrouter {m} HTTP {r.status_code} {r.text[:100]}"); continue
                for im in r.json()["choices"][0]["message"].get("images", []):
                    u = im["image_url"]["url"]
                    if u.startswith("data:"):
                        p = newpath("or", "png"); open(p, "wb").write(base64.b64decode(u.split(",", 1)[1]))
                        if okimg(p): add(p, "img", "ai", f"AI-generated image (OpenRouter {m})"); log("openrouter ok"); return
        except Exception as e: log(f"openrouter error {str(e)[:80]}")


def gemini_image(prompt):
    ks = valid_keys(keys())
    if not ks: return
    models = pick_models(list_models(ks[0]) or [], "image")
    for m in models[:1]:
        r = gpost(ks[i % len(ks)], m, {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}}, 150)
        if r.status_code != 200: log(f"gemini image {m} HTTP {r.status_code} {r.text[:80]}".replace("\n", " ")); return
        for p in r.json().get("candidates", [{}])[0].get("content", {}).get("parts", []):
            d = p.get("inlineData") or p.get("inline_data")
            if d and d.get("data"):
                path = newpath("gem", "png"); open(path, "wb").write(base64.b64decode(d["data"])); add(path, "img", "ai", "AI-generated image (Google Gemini)"); log("gemini image ok"); return


# ---- Gemini Vision judge
def thumb(c):
    src = c["path"]
    if c["kind"] == "clip":
        src = c["path"] + ".jpg"; subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1", "-i", c["path"], "-frames:v", "1", src], check=False)
    im = Image.open(src).convert("RGB"); im.thumbnail((384, 384)); b = io.BytesIO(); im.save(b, "JPEG", quality=70); return base64.b64encode(b.getvalue()).decode()


def judge(cands):
    ks = valid_keys(keys())
    if not ks: return None
    models = pick_models(list_models(ks[0]) or [], "text")
    brief = "; ".join(s.get("q") or s.get("p", "") for s in shots)
    parts = [{"text": f"Persian fact: {sl['title']} - {sl['speech']}\nVisual subjects wanted: {brief}\n\nRate each numbered image 0-10 as a full-screen vertical video background for THIS fact. 10 = clearly shows the actual subject, sharp, striking, good colors. 0 = unrelated. "
                      "Give 0-3 to diagrams, charts, maps, anything with prominent text, logos, watermarks, collages, unrelated people, blurry or tiny subjects. Return ONLY JSON: [{\"i\":0,\"score\":7}, ...] covering every image."}]
    for n, c in enumerate(cands):
        try: parts += [{"text": f"Image {n}:"}, {"inline_data": {"mime_type": "image/jpeg", "data": thumb(c)}}]
        except Exception as e: log(f"thumb fail {n}: {e}"); parts += [{"text": f"Image {n}: (unreadable, score 0)"}]
    for m in (models[:3] + [x for x in models[3:] if "lite" not in x][:3]):
        for k in (ks[i % len(ks):] + ks[:i % len(ks)])[:2]:
            try: r = gpost(k, m, {"contents": [{"role": "user", "parts": parts}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0}}, 90)
            except Exception as e: log(f"judge net error {e}"); continue
            if r.status_code != 200:
                log(f"judge {m} HTTP {r.status_code}"); time.sleep(4 if r.status_code in (429, 503) else 0); continue
            try:
                arr = json.loads(re.sub(r"^```(?:json)?|```$", "", r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()).strip())
                sc = {int(x["i"]): float(x["score"]) for x in arr}; log(f"judge ok via {m}"); return sc
            except Exception as e: log(f"judge parse error {e}")
    return None


# ---- collect
qs = [s.get("q") for s in shots if s.get("q")][:4]; main_q = sl.get("wiki_query") or (qs[0] if qs else "")
steps = []
if main_q: steps.append(("wikipedia", lambda: wikipedia(main_q, 4)))
for q in qs[:3]:
    if q != main_q: steps.append((f"wikipedia:{q}", lambda q=q: wikipedia(q, 2)))
for q in qs[:3]:
    steps += [(f"commons:{q}", lambda q=q: commons(q, 2)), (f"openverse:{q}", lambda q=q: openverse(q, 2)), (f"pexels:{q}", lambda q=q: (pexels(q), pixabay(q)))]
if sl.get("nasa_query"): steps.append(("nasa", lambda: nasa(sl["nasa_query"], 2)))
ps = [s.get("p") for s in shots if s.get("p")] or [sl.get("image_prompt", "")]
suffix = ". Vertical 9:16, vivid, photorealistic, sharp, no text, no letters, no watermark."
steps += [("gemini-img", lambda: gemini_image(ps[0] + suffix))]
for name, fn in steps:
    try: fn()
    except Exception as e: log(f"{name} failed: {str(e)[:120]}")
log(f"candidates: {len(CAND)} -> {sorted(set(c['src'] for c in CAND))}")
CAND = CAND[:18]
sc = judge(CAND) if CAND else {}
if sc is None:
    log("judge unavailable: falling back to source heuristics"); sc = {n: {"wp": 7, "nasa": 7, "pex": 7, "cm": 6, "ov": 5, "pix": 6, "ai": 5}.get(c["src"], 5) for n, c in enumerate(CAND)}
rank = sorted(range(len(CAND)), key=lambda n: -sc.get(n, 0))
for n in rank: log(f"score {sc.get(n, 0):>4} {CAND[n]['src']:5} {os.path.basename(CAND[n]['path'])} | {CAND[n]['credit'][:60]}")
keep = [n for n in rank if sc.get(n, 0) >= 6][:4]
if len(keep) < 2: keep = [n for n in rank if sc.get(n, 0) >= 4][:3]
cr = []
for k, n in enumerate(keep):
    c = CAND[n]; ext = "mp4" if c["kind"] == "clip" else "jpg"
    if c["kind"] == "img": Image.open(c["path"]).convert("RGB").save(f"{D}/{k}_{c['src']}.jpg", quality=92)
    else: shutil.copy(c["path"], f"{D}/{k}_{c['src']}.mp4")
    cr.append(c["credit"])
open(f"{D}/credits.txt", "w").write("\n".join(cr))
log(f"slide {i}: kept {len(keep)} of {len(CAND)}: {[(CAND[n]['src'], sc.get(n)) for n in keep]}")
