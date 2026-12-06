#!/usr/bin/env python3
"""Persian fun-facts video. Narration: Gemini 3.8 Flash TTS only (no fallback voice)."""
import os, re, io, sys, math, time, wave, base64, random, subprocess
import numpy as np, requests
from PIL import Image, ImageDraw, ImageFont, ImageChops
import arabic_reshaper
from bidi.algorithm import get_display

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out"); os.makedirs(OUT + "/audio", exist_ok=True)
W, H, FPS = int(os.getenv("VW", 1080)), int(os.getenv("VH", 1920)), 30
S = W / 1080.0
MODEL = "gemini-3.8-flash-tts"
VOICE = os.getenv("TTS_VOICE", "Puck")
SR = 24000
FAKE = os.getenv("FAKE_TTS") == "1"
LOG = []


def log(m):
    m = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[KEY]", str(m))
    print(m, flush=True); LOG.append(m)


def save_log():
    open(OUT + "/run_log.txt", "w").write("\n".join(LOG))


# ----------------------------------------------------------------- content
SLIDES = [
    dict(badge="!", title="باورت می‌شه؟!", body="۵ حقیقت عجیب که حتماً نمی‌دونستی",
         speech="سلام رفیق! باورت می‌شه اگه بگم پنج تا حقیقت عجیب برات دارم که تا حالا نشنیدی؟ آماده‌ای؟ بزن بریم!",
         style="Super excited, warm and playful Persian storyteller, friendly Tehrani accent, fast energetic pace",
         c=((255, 94, 98), (255, 153, 102))),
    dict(badge="۱", title="عسل هیچ‌وقت خراب نمی‌شه!",
         body="توی مقبره‌های مصر عسلی پیدا کردن که هزاران سال از عمرش می‌گذره، و هنوز هم خوردنیه!",
         speech="حقیقت اول: عسل هیچ‌وقت خراب نمی‌شه! باستان‌شناس‌ها توی مقبره‌های مصر عسلی پیدا کردن که هزاران سال از عمرش می‌گذره، و هنوز هم خوردنیه!",
         style="Amazed and curious, playful, friendly Tehrani accent, lively pace",
         c=((255, 193, 7), (255, 111, 0))),
    dict(badge="۲", title="اختاپوس سه تا قلب داره!",
         body="دو تا قلب برای آبشش‌ها و یکی برای بقیه‌ی بدن. خونش هم آبیه!",
         speech="حقیقت دوم: اختاپوس سه تا قلب داره! دو تا قلب برای رسوندن خون به آبشش‌ها و یکی برای بقیه‌ی بدن. و جالبه که خونش آبی رنگه!",
         style="Mysterious then amazed, playful, friendly Tehrani accent",
         c=((106, 17, 203), (37, 117, 252))),
    dict(badge="۳", title="روز زهره از سالش بیشتره!",
         body="زهره دویست و چهل و سه روز زمینی طول می‌کشه دور خودش بچرخه، ولی دور خورشید فقط دویست و بیست و پنج روز!",
         speech="حقیقت سوم: توی سیاره‌ی زهره، یک روز از یک سال بیشتره! زهره دویست و چهل و سه روز زمینی طول می‌کشه تا دور خودش بچرخه، ولی دور خورشید فقط دویست و بیست و پنج روز طول می‌کشه!",
         style="Wonder and excitement, like explaining a space secret to a friend, friendly Tehrani accent",
         c=((171, 71, 188), (255, 112, 67))),
    dict(badge="۴", title="موز در اصل یه توته!",
         body="از نظر گیاه‌شناسی موز توت حساب می‌شه، ولی توت‌فرنگی نه!",
         speech="حقیقت چهارم: موز از نظر گیاه‌شناسی یه توته! ولی توت‌فرنگی، توت حساب نمی‌شه! عجیبه، نه؟",
         style="Cheeky, funny and playful, friendly Tehrani accent",
         c=((251, 160, 30), (67, 160, 71))),
    dict(badge="۵", title="قنات؛ معجزه‌ی بدون پمپ",
         body="بیش از ۲۵۰۰ سال پیش، ایرانی‌ها فقط با شیب زمین آب رو کیلومترها دور می‌بردن!",
         speech="و حقیقت آخر، مخصوص خودمون: قنات‌های ایران! بیش از دو هزار و پانصد سال پیش، ایرانی‌ها بدون هیچ پمپی و فقط با شیب زمین، آب رو کیلومترها دور می‌بردن. چه نبوغی!",
         style="Proud, warm and inspired, friendly Tehrani accent, medium-fast pace",
         c=((0, 150, 136), (0, 188, 212))),
    dict(badge="؟", title="کدومش برات جالب‌تر بود؟",
         body="توی کامنت‌ها بگو و ویدیو رو برای یه دوست کنجکاو بفرست!",
         speech="خب رفیق، کدوم یکی برات جالب‌تر بود؟ توی کامنت‌ها بگو و این ویدیو رو برای یه دوست کنجکاو بفرست. تا ویدیوی بعدی، خدانگهدار!",
         style="Warm, cheerful and inviting, friendly Tehrani accent",
         c=((255, 94, 98), (106, 17, 203))),
]
LEAD, TAIL = 0.45, 0.8  # seconds before/after narration inside each slide


# ----------------------------------------------------------------- Gemini TTS
def pcm_to_wav(pcm, path):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm)


def tts(text, style, keys, path):
    if FAKE:
        n = int(SR * max(2.0, len(text) / 14.0)); t = np.arange(n) / SR
        a = (np.sin(2 * np.pi * 220 * t) * 0.15 * (np.sin(2 * np.pi * 3 * t) > 0)).astype(np.float32)
        pcm_to_wav((a * 32767).astype(np.int16).tobytes(), path); return
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    bodies = [
        {"contents": [{"role": "user", "parts": [{"text": text, "speechMetadata": {"style": style}}]}],
         "generationConfig": {"responseModalities": ["AUDIO"],
                              "speechConfig": {"voiceConfig": {"voice": VOICE}}}},
        {"contents": [{"role": "user", "parts": [{"text": text, "speech_metadata": {"style": style}}]}],
         "generationConfig": {"responseModalities": ["AUDIO"],
                              "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}}}},
        {"contents": [{"role": "user", "parts": [{"text": text}]}],
         "generationConfig": {"responseModalities": ["AUDIO"],
                              "speechConfig": {"voiceConfig": {"voice": VOICE}}}},
    ]
    for ki, k in enumerate(keys):
        for bi, b in enumerate(bodies):
            for attempt in range(4):
                try:
                    r = requests.post(url, headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                                      json=b, timeout=240)
                except Exception as e:
                    log(f"TTS key#{ki} schema#{bi}: network error {e}"); break
                if r.status_code == 200:
                    try:
                        parts = r.json()["candidates"][0]["content"]["parts"]
                        inl = next(p for p in parts if "inlineData" in p or "inline_data" in p)
                        d = inl.get("inlineData") or inl.get("inline_data")
                        raw = base64.b64decode(d["data"])
                        if raw[:4] == b"RIFF": open(path, "wb").write(raw)
                        else: pcm_to_wav(raw, path)
                        log(f"TTS ok: key#{ki} schema#{bi} mime={d.get('mimeType') or d.get('mime_type')} bytes={len(raw)}")
                        return
                    except Exception as e:
                        log(f"TTS parse error: {e} :: {r.text[:300]}"); break
                log(f"TTS key#{ki} schema#{bi} try{attempt}: HTTP {r.status_code} {r.text[:400]}")
                if r.status_code in (429, 500, 503):
                    time.sleep(25 * (attempt + 1)); continue
                break
    raise RuntimeError("Gemini 3.8 TTS failed for all keys/schemas (see run_log.txt)")


def read_wav(path):
    with wave.open(path) as w:
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        a = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1: a = a.reshape(-1, ch).mean(axis=1)
    if sr != SR: a = np.interp(np.linspace(0, len(a) - 1, int(len(a) * SR / sr)), np.arange(len(a)), a)
    return a.astype(np.float32)


# ----------------------------------------------------------------- audio (music + sfx)
def synth_music(dur):
    n = int(dur * SR); out = np.zeros(n, np.float32); bpm = 104; beat = 60.0 / bpm; step = beat / 2
    chords = [(48, [0, 4, 7, 12]), (45, [0, 3, 7, 12]), (53, [0, 4, 7, 12]), (55, [0, 4, 7, 11])]
    f = lambda m: 440.0 * 2 ** ((m - 69) / 12.0)
    def tone(freq, d, amp):
        m = int(d * SR); t = np.arange(m) / SR
        e = np.exp(-t * 5.0) * np.minimum(1, t * 200)
        return amp * e * (np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(4 * np.pi * freq * t))
    i = 0; t0 = 0.0
    while t0 < dur:
        root, ivs = chords[(int(t0 / (beat * 8))) % 4]
        note = root + 12 + ivs[i % 4] + (12 if i % 8 in (5, 6) else 0)
        s = int(t0 * SR); x = tone(f(note), 0.5, 0.10)
        out[s:s + len(x)] += x[: n - s]
        if i % 8 == 0:
            s = int(t0 * SR); x = tone(f(root - 12), 1.2, 0.16); out[s:s + len(x)] += x[: n - s]
        if i % 2 == 1:
            s = int(t0 * SR); m = int(0.04 * SR); x = np.random.randn(m) * np.linspace(1, 0, m) * 0.025
            out[s:s + m] += x[: n - s]
        i += 1; t0 += step
    fade = int(1.2 * SR); out[:fade] *= np.linspace(0, 1, fade); out[-fade:] *= np.linspace(1, 0, fade)
    return out


def whoosh(): 
    m = int(0.45 * SR); x = np.linspace(0, 1, m); env = np.sin(np.pi * x) ** 2
    nz = np.convolve(np.random.randn(m), np.ones(10) / 10, "same")
    return (nz * env * 0.22).astype(np.float32)


def ding():
    m = int(0.35 * SR); t = np.arange(m) / SR
    return ((np.sin(2 * np.pi * 988 * t) + 0.6 * np.sin(2 * np.pi * 1480 * t)) * np.exp(-t * 9) * 0.14).astype(np.float32)


# ----------------------------------------------------------------- text/graphics
FONT_PATH = os.path.join(HERE, "assets", "Vazirmatn-Bold.ttf")
shaper = arabic_reshaper.ArabicReshaper()
def fnt(sz): return ImageFont.truetype(FONT_PATH, max(8, int(sz * S)), layout_engine=ImageFont.Layout.BASIC)
def shape(t): return get_display(shaper.reshape(t))


def wrap(text, f, maxw):
    lines, cur = [], []
    for w in text.split():
        if not cur or f.getlength(shape(" ".join(cur + [w]))) <= maxw: cur.append(w)
        else: lines.append(" ".join(cur)); cur = [w]
    if cur: lines.append(" ".join(cur))
    return lines


def text_layer(txt, f, w, h, fill=(255, 255, 255), shadow=(0, 0, 0, 120)):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(im); s = shape(txt)
    d.text((w // 2 + int(3 * S), h // 2 + int(5 * S)), s, font=f, fill=shadow, anchor="mm")
    d.text((w // 2, h // 2), s, font=f, fill=fill + (255,), anchor="mm"); return im


def ease_back(x):
    x = max(0.0, min(1.0, x)); c1 = 1.70158; c3 = c1 + 1
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def put(base, im, cx, cy, scale=1.0, alpha=1.0, dy=0):
    if alpha <= 0.01 or scale <= 0.01: return
    if scale != 1.0: im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.BILINEAR)
    a = im.getchannel("A")
    if alpha < 1.0: a = ImageChops.multiply(a, Image.new("L", a.size, int(255 * alpha)))
    base.paste(im.convert("RGB"), (int(cx - im.width / 2), int(cy - im.height / 2 + dy)), a)


def make_bg(c1, c2):
    y = np.linspace(0, 1, H)[:, None, None]; x = np.linspace(0, 1, W)[None, :, None]
    t = y * 0.8 + x * 0.2
    return Image.fromarray((np.array(c1)[None, None] * (1 - t) + np.array(c2)[None, None] * t).astype(np.uint8), "RGB")


class SlideArt:
    def __init__(self, idx, sl, dur):
        self.i, self.sl, self.dur = idx, sl, dur
        self.bg = make_bg(*sl["c"]); rnd = random.Random(idx * 7 + 3)
        self.bok = [(rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(40, 140) * S, rnd.uniform(25, 70) * S, rnd.randint(25, 60)) for _ in range(11)]
        tf, bf = fnt(88), fnt(58)
        self.title = [text_layer(l, tf, W, int(150 * S)) for l in wrap(sl["title"], tf, W - 160 * S)]
        self.body = [text_layer(l, bf, W, int(104 * S)) for l in wrap(sl["body"], bf, W - 220 * S)]
        r = int(150 * S); self.badge_r = r
        b = Image.new("RGBA", (r * 2 + 40, r * 2 + 40), (0, 0, 0, 0)); d = ImageDraw.Draw(b)
        d.ellipse((24, 30, r * 2 + 24, r * 2 + 30), fill=(0, 0, 0, 70))
        d.ellipse((20, 20, r * 2 + 20, r * 2 + 20), fill=(255, 255, 255, 245))
        c = sl["c"][0]; d.text((r + 20, r + 6), shape(sl["badge"]), font=fnt(190 if sl["badge"] not in "!؟" else 210),
                               fill=c + (255,), anchor="mm"); self.badge = b
        ch = len(self.body) * int(104 * S) + int(90 * S)
        card = Image.new("RGBA", (W - int(120 * S), ch), (0, 0, 0, 0))
        ImageDraw.Draw(card).rounded_rectangle((0, 0, card.width - 1, ch - 1), int(46 * S), fill=(0, 0, 0, 78))
        self.card = card
        gf = fnt(1100); self.ghost = text_layer(sl["badge"], gf, W, int(1300 * S), fill=(255, 255, 255), shadow=(0, 0, 0, 0))
        a = self.ghost.getchannel("A").point(lambda v: int(v * 0.10)); self.ghost.putalpha(a)

    def frame(self, t, gt, total):
        im = self.bg.copy(); sm = Image.new("RGBA", (W // 4, H // 4), (0, 0, 0, 0)); d = ImageDraw.Draw(sm)
        for (x, y0, r, sp, al) in self.bok:
            y = (y0 - sp * gt) % (H + 2 * r) - r; xx = x + math.sin(gt * 0.6 + x) * 30 * S
            d.ellipse(((xx - r) / 4, (y - r) / 4, (xx + r) / 4, (y + r) / 4), fill=(255, 255, 255, al))
        big = sm.resize((W, H), Image.BILINEAR); im.paste(big.convert("RGB"), (0, 0), big.getchannel("A"))
        put(im, self.ghost, W / 2, H * 0.40, alpha=1.0, dy=math.sin(gt) * 10)
        pop = ease_back(t / 0.55)
        put(im, self.badge, W / 2, 400 * S, scale=pop * (1 + 0.035 * math.sin(t * 5)), alpha=min(1, t / 0.2))
        ty = 690 * S
        for k, lay in enumerate(self.title):
            tt = t - 0.25 - 0.12 * k; put(im, lay, W / 2, ty + k * 135 * S, scale=0.85 + 0.15 * ease_back(tt / 0.5), alpha=min(1, tt / 0.25))
        n = len(self.body); span = max(0.8, self.dur - LEAD - TAIL - 1.2)
        cy0 = 1010 * S; ca = min(1, max(0, (t - 0.7) / 0.35))
        put(im, self.card, W / 2, cy0 + self.card.height / 2, alpha=ca)
        for k, lay in enumerate(self.body):
            st = 0.9 + span * k / max(1, n); a = min(1, max(0, (t - st) / 0.3))
            put(im, lay, W / 2, cy0 + 60 * S + k * 104 * S, alpha=a, dy=(1 - a) * 28 * S)
        dd = ImageDraw.Draw(im); m = len(SLIDES); gap = 44 * S
        for j in range(m):
            cx = W / 2 + (j - (m - 1) / 2) * gap; r = (11 if j == self.i else 7) * S
            bgc = self.bg.getpixel((int(cx), int(110 * S)))
            col = (255, 255, 255) if j <= self.i else tuple(int(bgc[q] * 0.6 + 255 * 0.4) for q in range(3))
            dd.ellipse((cx - r, 110 * S - r, cx + r, 110 * S + r), fill=col)
        bw = W - 160 * S; by = H - 110 * S
        dd.rounded_rectangle((80 * S, by, 80 * S + bw, by + 16 * S), 8 * S, fill=tuple(int(c * 0.6) for c in self.sl["c"][1]))
        pw = max(16 * S, bw * gt / total); dd.rounded_rectangle((80 * S, by, 80 * S + pw, by + 16 * S), 8 * S, fill=(255, 255, 255))
        if self.i > 0 and t < 0.22:
            fl = Image.new("RGB", (W, H), (255, 255, 255)); im = Image.blend(im, fl, 0.55 * (1 - t / 0.22))
        return im


# ----------------------------------------------------------------- main
def main():
    keys = [k.strip() for k in re.split(r"[\n,]", os.getenv("GEMINI_API_KEYS", "")) if k.strip()]
    if not keys and not FAKE: raise SystemExit("GEMINI_API_KEYS is empty")
    log(f"Model: {MODEL} | voice: {VOICE} | keys available: {len(keys)} | size {W}x{H}")
    narr = []
    for i, sl in enumerate(SLIDES):
        p = f"{OUT}/audio/s{i}.wav"; tts(sl["speech"], sl["style"], keys, p)
        a = read_wav(p); narr.append(a); log(f"slide {i}: narration {len(a)/SR:.2f}s")
        if not FAKE: time.sleep(5)
    durs = [LEAD + len(a) / SR + TAIL + (0.3 if i == 0 else 0) for i, a in enumerate(narr)]
    total = sum(durs); log(f"total duration {total:.1f}s")
    n = int(total * SR); nar = np.zeros(n, np.float32); fx = np.zeros(n, np.float32); starts = []
    t = 0.0
    for i, a in enumerate(narr):
        starts.append(t); s = int((t + LEAD) * SR); nar[s:s + len(a)] += a
        for e, off in ((whoosh(), 0.0), (ding(), 0.12)):
            if i == 0 and off == 0.0: continue
            q = int((t + off) * SR); fx[q:q + len(e)] += e[: n - q]
        t += durs[i]
    env = np.convolve(np.abs(nar), np.ones(int(0.12 * SR)) / int(0.12 * SR), "same"); duck = 1 - 0.65 * np.clip(env * 12, 0, 1)
    mix = nar * 1.0 + synth_music(total)[:n] * duck * 1.3 + fx
    mix = np.tanh(mix * 1.1) * 0.95
    pcm_to_wav((mix * 32767).astype(np.int16).tobytes(), OUT + "/mix.wav")
    arts = [SlideArt(i, sl, durs[i]) for i, sl in enumerate(SLIDES)]
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", OUT + "/mix.wav", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-shortest", OUT + "/video.mp4"]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE); gt = 0.0; thumb_done = False
    for i, art in enumerate(arts):
        for fr in range(int(round(durs[i] * FPS))):
            t = fr / FPS; im = art.frame(t, starts[i] + t, total)
            if i == 1 and not thumb_done and t > 2.2: im.save(OUT + "/thumbnail.jpg", quality=90); thumb_done = True
            pr.stdin.write(np.asarray(im, dtype=np.uint8).tobytes())
    pr.stdin.close(); rc = pr.wait(); log(f"ffmpeg exit {rc}")
    open(OUT + "/script.txt", "w").write("\n\n".join(f"[{i}] {s['title']}\n{s['speech']}" for i, s in enumerate(SLIDES)))
    if rc: raise SystemExit("ffmpeg failed")


if __name__ == "__main__":
    try: main()
    finally: save_log()
