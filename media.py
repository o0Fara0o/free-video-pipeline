"""WORKER: gathers visuals for one slide: Gemini-generated images + Wikimedia/NASA/Pexels images & short clips."""
import sys, os, re, json, base64, subprocess, html, requests
from common import *
i = int(sys.argv[1]); D = f"out/media/s{i}"; os.makedirs(D, exist_ok=True); logfile(f"{D}/media.log")
sl = json.load(open("out/episode.json"))["slides"][i]; credits = []
S = requests.Session(); S.headers.update(UA)


def save_credit(t): credits.append(t); open(f"{D}/credits.txt", "w").write("\n".join(credits))


def dl(url, path, maxmb=25):
    r = S.get(url, timeout=60, stream=True); r.raise_for_status(); n = 0
    with open(path, "wb") as f:
        for ch in r.iter_content(1 << 16):
            n += len(ch); f.write(ch)
            if n > maxmb << 20: raise RuntimeError("too big")
    return path


def gen_images(n=2):
    ks = valid_keys(keys())
    if not ks or not sl.get("image_prompt"): return
    o = i % len(ks); ks = ks[o:] + ks[:o]; models = pick_models(list_models(ks[0]) or [], "image"); log(f"image models: {models[:4]}")
    got = 0
    for v, suffix in enumerate(["", ", different angle, close-up"][:n]):
        done = False
        for m in models[:3]:
            for k in ks[:3]:
                for cfg in ({"responseModalities": ["TEXT", "IMAGE"], "imageConfig": {"aspectRatio": "9:16"}}, {"responseModalities": ["TEXT", "IMAGE"]}):
                    prompt = f"{sl['image_prompt']}{suffix}. Vertical 9:16, vibrant, eye-catching, no text, no letters, no watermark."
                    try: r = gpost(k, m, {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": cfg}, 180)
                    except Exception as e: log(f"gen net error {e}"); continue
                    if r.status_code != 200:
                        log(f"gen {m} HTTP {r.status_code} {r.text[:100]}".replace("\n", " "))
                        if r.status_code == 429 and "limit: 0" in r.text: return
                        continue
                    for p in r.json().get("candidates", [{}])[0].get("content", {}).get("parts", []):
                        d = p.get("inlineData") or p.get("inline_data")
                        if d and d.get("data"):
                            open(f"{D}/a_gen{v}.png", "wb").write(base64.b64decode(d["data"])); done = True; got += 1; log(f"AI image {v} ok via {m}"); break
                    if done: break
                if done: break
            if done: break
    if got: save_credit("AI-generated images (Google Gemini)")


def wiki(q, kind, want):
    ft = "bitmap" if kind == "img" else "video"
    p = dict(action="query", generator="search", gsrsearch=f"{q} filetype:{ft}", gsrnamespace=6, gsrlimit=15, prop="imageinfo",
             iiprop="url|size|mime|extmetadata", iiurlwidth=1600, format="json")
    r = S.get("https://commons.wikimedia.org/w/api.php", params=p, timeout=30).json()
    pages = sorted(r.get("query", {}).get("pages", {}).values(), key=lambda x: x.get("index", 99)); n = 0
    for pg in pages:
        ii = (pg.get("imageinfo") or [{}])[0]; md = ii.get("extmetadata", {}); lic = md.get("LicenseShortName", {}).get("value", "")
        if not re.search(r"CC0|Public domain|PD|CC BY", lic) or re.search(r"NC|ND", lic): continue
        art = html.unescape(re.sub(r"<[^>]+>", "", md.get("Artist", {}).get("value", "unknown")))[:60]
        try:
            if kind == "img":
                if ii.get("width", 0) < 800 or ii.get("mime") not in ("image/jpeg", "image/png"): continue
                dl(ii.get("thumburl") or ii["url"], f"{D}/b_web{n}.jpg", 12)
            else:
                clip(ii["url"], f"{D}/c_clip{n}.mp4")
            save_credit(f"{pg['title'].replace('File:', '')} - {art} ({lic}) via Wikimedia Commons"); n += 1; log(f"wiki {kind} ok: {pg['title']}")
        except Exception as e: log(f"wiki {kind} skip: {e}")
        if n >= want: break


def clip(url, out, dur=4.0):
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-user_agent", UA["User-Agent"], "-ss", "1", "-t", str(dur), "-i", url, "-an",
           "-vf", "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,fps=30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", out]
    subprocess.run(cmd, timeout=120, check=True)
    if not os.path.exists(out) or os.path.getsize(out) < 20000: raise RuntimeError("empty clip")


def nasa(q, kind, want):
    r = S.get("https://images-api.nasa.gov/search", params={"q": q, "media_type": kind}, timeout=30).json()
    n = 0
    for it in r.get("collection", {}).get("items", [])[:8]:
        try:
            urls = S.get(it["href"], timeout=30).json()
            pick = None
            for suf in (("~large.jpg", "~medium.jpg", "~orig.jpg") if kind == "image" else ("~mobile.mp4", "~small.mp4", "~medium.mp4")):
                pick = next((u for u in urls if u.endswith(suf)), None)
                if pick: break
            if not pick: continue
            pick = pick.replace("http://", "https://")
            if kind == "image": dl(pick, f"{D}/b_nasa{n}.jpg", 15)
            else: clip(pick, f"{D}/c_nasa{n}.mp4")
            save_credit(f"{it['data'][0].get('title', 'NASA')[:70]} - NASA (public domain)"); n += 1; log(f"nasa {kind} ok")
        except Exception as e: log(f"nasa skip: {e}")
        if n >= want: break


def pexels(q, want=2):
    k = os.getenv("PEXELS_API_KEY")
    if not k: return
    r = S.get("https://api.pexels.com/videos/search", headers={"Authorization": k}, params={"query": q, "orientation": "portrait", "per_page": 5}, timeout=30).json()
    n = 0
    for v in r.get("videos", []):
        f = sorted([x for x in v["video_files"] if x["file_type"] == "video/mp4" and x["width"] <= 1100], key=lambda x: -x["width"])
        if not f: continue
        try: clip(f[0]["link"], f"{D}/c_pex{n}.mp4"); save_credit(f"Video by {v['user']['name']} on Pexels"); n += 1
        except Exception as e: log(f"pexels skip: {e}")
        if n >= want: break


def hf_image():
    toks = [t for t in re.split(r"[\n,\s]+", os.getenv("HF_TOKENS", "")) if t]
    if not toks or not sl.get("image_prompt") or any(f.startswith("a_gen") for f in os.listdir(D)): return
    prompt = f"{sl['image_prompt']}. Vertical, vibrant, eye-catching, no text."
    for t in toks[i % len(toks):] + toks[:i % len(toks)]:
        try:
            r = requests.post("https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell", timeout=150,
                              headers={"Authorization": "Bearer " + t}, json={"inputs": prompt, "parameters": {"width": 768, "height": 1344}})
        except Exception as e: log(f"hf net error {e}"); continue
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
            open(f"{D}/a_gen_hf.png", "wb").write(r.content); save_credit("AI-generated image (FLUX.1-schnell)"); log("HF image ok"); return
        log(f"hf HTTP {r.status_code} {r.text[:100]}".replace("\n", " "))


def lic_check(fname):
    r = S.get("https://commons.wikimedia.org/w/api.php", params=dict(action="query", titles="File:" + fname, prop="imageinfo", iiprop="extmetadata", format="json"), timeout=30).json()
    pg = next(iter(r.get("query", {}).get("pages", {}).values()), {}); md = (pg.get("imageinfo") or [{}])[0].get("extmetadata", {})
    lic = md.get("LicenseShortName", {}).get("value", ""); art = html.unescape(re.sub(r"<[^>]+>", "", md.get("Artist", {}).get("value", "unknown")))[:60]
    return (bool(re.search(r"CC0|Public domain|PD|CC BY", lic)) and not re.search(r"NC|ND", lic)), f"{fname} - {art} ({lic}) via Wikipedia/Wikimedia Commons"


def wikipedia(q, want=4):
    from urllib.parse import quote
    api = "https://en.wikipedia.org/w/api.php"; n = 0; seen = set()
    def add(name, url):
        nonlocal n
        if name in seen: return
        seen.add(name)
        try:
            ok, cr = lic_check(name)
            if not ok: return
            dl(url, f"{D}/b_wp{n}.jpg", 12); save_credit(cr); n += 1; log(f"wikipedia ok: {name}")
        except Exception as e: log(f"wikipedia skip {name}: {e}")
    r = S.get(api, timeout=30, params=dict(action="query", titles=q, redirects=1, prop="pageimages|images", piprop="name|thumbnail", pithumbsize=1600, imlimit=40, format="json")).json()
    pg = next(iter(r.get("query", {}).get("pages", {}).values()), {})
    th = pg.get("thumbnail")
    if th and re.search(r"\.(jpe?g|png)$", pg.get("pageimage", ""), re.I) and th.get("width", 0) >= 700: add(pg["pageimage"], th["source"])
    for im in pg.get("images", []):
        name = im["title"].replace("File:", "")
        if n >= want: break
        if re.search(r"\.jpe?g$", name, re.I) and not re.search(r"icon|logo|flag|symbol|map|commons|wiki|stub|edit|question|diagram|chart", name, re.I):
            add(name, f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(name)}?width=1400")
    if n == 0 and not pg.get("missing") is None or n == 0:
        r = S.get(api, timeout=30, params=dict(action="query", generator="search", gsrsearch=q, gsrlimit=1, prop="pageimages", piprop="name|thumbnail", pithumbsize=1600, format="json")).json()
        for p in r.get("query", {}).get("pages", {}).values():
            if p.get("thumbnail") and p.get("pageimage"): add(p["pageimage"], p["thumbnail"]["source"])


for name, fn in (("ai", lambda: gen_images(2)),
                 ("wikipedia", lambda: sl["wiki_query"] and wikipedia(sl["wiki_query"], 4)),
                 ("wiki-img", lambda: sl["wiki_query"] and len([f for f in os.listdir(D) if f.startswith("b_")]) < 2 and wiki(sl["wiki_query"], "img", 2)),
                 ("nasa-img", lambda: sl["nasa_query"] and nasa(sl["nasa_query"], "image", 2)),
                 ("nasa-vid", lambda: sl["nasa_query"] and nasa(sl["nasa_query"], "video", 1)),
                 ("pexels", lambda: sl["wiki_query"] and pexels(sl["wiki_query"]))):
    try: fn()
    except Exception as e: log(f"{name} failed: {e}")
log(f"slide {i} assets: {sorted(os.listdir(D))}")
