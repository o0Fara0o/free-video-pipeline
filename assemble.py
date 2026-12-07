"""ASSEMBLER: fast-paced edit (rapid cuts, punch-ins, whip pushes, flashes, shakes, kinetic Persian captions, synth music+SFX)."""
import os, re, glob, math, json, random, subprocess, wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageChops
import arabic_reshaper
from bidi.algorithm import get_display
from common import log, logfile, pcm_to_wav, SR

logfile("out/logs/assemble.log")
W, H, FPS = int(os.getenv("VW", 1080)), int(os.getenv("VH", 1920)), 30
S = W / 1080.0
ep = json.load(open("out/episode.json")); SL = ep["slides"]; N = len(SL)
LEAD, TAIL = 0.25, 0.35
FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "Vazirmatn-Bold.ttf")
shaper = arabic_reshaper.ArabicReshaper()
def fnt(sz): return ImageFont.truetype(FONT, max(8, int(sz * S)), layout_engine=ImageFont.Layout.BASIC)
def shape(t): return get_display(shaper.reshape(t))
def lerp(a, b, u): return a + (b - a) * u
def ease(u): u = max(0.0, min(1.0, u)); return 1 - (1 - u) ** 3
def back(u): u = max(0.0, min(1.0, u)); c1 = 1.70158; c3 = c1 + 1; return 1 + c3 * (u - 1) ** 3 + c1 * (u - 1) ** 2


def read_wav(p):
    with wave.open(p) as w:
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        a = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1: a = a.reshape(-1, ch).mean(axis=1)
    if sr != SR: a = np.interp(np.linspace(0, len(a) - 1, int(len(a) * SR / sr)), np.arange(len(a)), a)
    return a.astype(np.float32)


# ---------------------------------------------------------------- assets
def cover(im):
    sc = max(W / im.width, H / im.height); im = im.resize((max(W, int(im.width * sc + .5)), max(H, int(im.height * sc + .5))), Image.LANCZOS)
    x, y = (im.width - W) // 2, (im.height - H) // 2; return im.crop((x, y, x + W, y + H))


def gradient(c1, c2):
    y = np.linspace(0, 1, H)[:, None, None]; x = np.linspace(0, 1, W)[None, :, None]; t = y * .8 + x * .2
    return Image.fromarray((np.array(c1)[None, None] * (1 - t) + np.array(c2)[None, None] * t).astype(np.uint8), "RGB")


class Clip:
    def __init__(self, path):
        self.path = path
        try: self.dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]).decode().strip())
        except Exception: self.dur = 3.0
        self.p = None; self.last = None

    def start(self, ss, d):
        self.stop(); self.last = None
        self.p = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-ss", f"{ss:.2f}", "-i", self.path, "-t", f"{d + .3:.2f}", "-vf",
                                   f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def frame(self):
        buf = self.p.stdout.read(W * H * 3) if self.p else b""
        if len(buf) == W * H * 3: self.last = Image.frombuffer("RGB", (W, H), buf, "raw", "RGB", 0, 1)
        return self.last

    def stop(self):
        if self.p:
            try: self.p.stdout.close(); self.p.kill(); self.p.wait()
            except Exception: pass
        self.p = None


def load_assets(i):
    d = f"out/media/media-{i}"; gen, web, clips = [], [], []
    for f in sorted(glob.glob(d + "/*")):
        b = os.path.basename(f)
        try:
            if f.endswith(".mp4"): clips.append(("clip", Clip(f)))
            elif f.endswith((".png", ".jpg", ".jpeg")):
                im = cover(Image.open(f).convert("RGB")); (gen if b.startswith("a_") else web).append(("img", im))
        except Exception as e: log(f"asset skip {b}: {e}")
    out = []
    for k in range(max(len(gen), len(web), len(clips))):
        for lst in (gen, clips, web):
            if k < len(lst): out.append(lst[k])
    if not out: out = [("img", gradient(*SL[i]["c"]))]
    log(f"slide {i}: {len(gen)} AI img, {len(web)} web img, {len(clips)} clips")
    return out


# ---------------------------------------------------------------- text layers
def stroke_layer(txt, size, fill=(255, 255, 255), stroke=(0, 0, 0), sw=10, maxw=None):
    f = fnt(size); s = shape(txt)
    while maxw and f.getlength(s) > maxw and size > 30: size -= 6; f = fnt(size)
    w = int(f.getlength(s) + 4 * sw * S + 20); h = int(size * S * 1.7)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.text((w // 2, h // 2), s, font=f, fill=fill + (255,), anchor="mm", stroke_width=int(sw * S), stroke_fill=stroke + (255,)); return im


def wrap(text, size, maxw):
    f = fnt(size); lines, cur = [], []
    for w in text.split():
        if not cur or f.getlength(shape(" ".join(cur + [w]))) <= maxw: cur.append(w)
        else: lines.append(" ".join(cur)); cur = [w]
    if cur: lines.append(" ".join(cur))
    return lines


def put(base, im, cx, cy, scale=1.0, alpha=1.0):
    if alpha <= .01 or scale <= .01: return
    if scale != 1.0: im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.BILINEAR)
    a = im.getchannel("A")
    if alpha < 1: a = ImageChops.multiply(a, Image.new("L", a.size, int(255 * alpha)))
    base.paste(im.convert("RGB"), (int(cx - im.width / 2), int(cy - im.height / 2)), a)


def pill(txt, c, size=54):
    f = fnt(size); s = shape(txt); w = int(f.getlength(s) + 90 * S); h = int(size * S * 1.9)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), h // 2, fill=tuple(int(x * .75) for x in c) + (235,), outline=(255, 255, 255, 255), width=int(4 * S))
    d.text((w // 2, h // 2), s, font=f, fill=(255, 255, 255, 255), anchor="mm"); return im


def make_vignette():
    a = np.zeros((H, W), np.float32); y = np.arange(H)[:, None] / H
    a += np.clip((0.2 - y) / 0.2, 0, 1) * 0.45 + np.clip((y - 0.55) / 0.45, 0, 1) * 0.62
    return Image.fromarray((a * 255).astype(np.uint8) * np.ones((1, W), np.uint8), "L")


VIG = make_vignette()


def chunks(speech):
    words = speech.split(); out = []; cur = []
    for w in words:
        cur.append(w)
        if len(cur) >= 3 or (len(cur) == 2 and sum(len(x) for x in cur) > 14) or re.search(r"[!؟?.،:]$", w): out.append(" ".join(cur)); cur = []
    if cur: out.append(" ".join(cur))
    return out


# ---------------------------------------------------------------- shot planning
TR = ["punch", "push", "flash", "punch", "shake", "push"]


def plan(i, D, assets):
    r = random.Random(100 + i); t = 0.0; k = 0; shots = []
    while t < D - 0.2:
        d = r.choice([0.8, 1.0, 1.2, 1.4, 1.6])
        if D - (t + d) < 0.6: d = D - t
        kind, a = assets[k % len(assets)]
        shots.append(dict(kind=kind, a=a, t0=t, d=d, tr=("flash" if k == 0 and i > 0 else "punch" if k == 0 else TR[(k + i) % len(TR)]),
                          z0=r.choice([1.0, 1.28]), z1=r.choice([1.28, 1.0]), px=r.random(), py=r.random(), px1=r.random(), py1=r.random(), k=k))
        if shots[-1]["z0"] == shots[-1]["z1"]: shots[-1]["z1"] = 1.28 if shots[-1]["z0"] == 1.0 else 1.0
        t += d; k += 1
    return shots


def shot_frame(sh, f, nf):
    u = f / max(1, nf - 1)
    if sh["kind"] == "clip":
        im = sh["a"].frame()
        if im is None: im = Image.new("RGB", (W, H))
        z = lerp(1.0, 1.12, u); win = (W / z, H / z)
        return im.resize((W, H), Image.BILINEAR, box=((W - win[0]) / 2, (H - win[1]) / 2, (W + win[0]) / 2, (H + win[1]) / 2)) if z > 1.001 else im
    z = lerp(sh["z0"], sh["z1"], ease(u)) + 0.001; z = max(z, 1.001); ww, hh = W / z, H / z
    x0 = (W - ww) * lerp(sh["px"], sh["px1"], u); y0 = (H - hh) * lerp(sh["py"], sh["py1"], u)
    return sh["a"].resize((W, H), Image.BILINEAR, box=(x0, y0, x0 + ww, y0 + hh))


def main():
    narr = []
    for i in range(N):
        p = glob.glob(f"out/tts/tts-{i}/s{i}.wav") or glob.glob(f"out/tts/s{i}/s{i}.wav")
        if not p: raise SystemExit(f"missing narration for slide {i}")
        narr.append(read_wav(p[0]))
    durs = [LEAD + len(a) / SR + TAIL for a in narr]; total = sum(durs); log(f"total {total:.1f}s, slides {[round(d, 1) for d in durs]}")
    n = int(total * SR); nar = np.zeros(n, np.float32); fx = np.zeros(n, np.float32); starts = []; t = 0.0
    all_shots = []
    for i in range(N):
        starts.append(t); s = int((t + LEAD) * SR); nar[s:s + len(narr[i])] += narr[i]
        A = load_assets(i) if SL[i].get("kind") == "fact" or i not in (0, N - 1) else None
        if A is None: all_shots.append(None)
        else: all_shots.append(plan(i, durs[i], A))
        sh = all_shots[-1] or []
        for q in sh:
            e = whoosh() if q["tr"] in ("push", "flash") else thump()
            if i == 0 and q["k"] == 0: continue
            p = int((t + q["t0"]) * SR); fx[p:p + len(e)] += e[:max(0, n - p)]
        d = ding(); p = int((t + 0.05) * SR); fx[p:p + len(d)] += d[:max(0, n - p)]
        t += durs[i]
    pool = [q["a"] for i in range(1, N - 1) for q in (all_shots[i] or []) if q["kind"] == "img"]
    seen = []; [seen.append(x) for x in pool if all(x is not y for y in seen)]
    for i in (0, N - 1):
        if all_shots[i] is None:
            assets = [("img", x) for x in (seen[::2] + seen[1::2])] or [("img", gradient(*SL[i]["c"]))]
            all_shots[i] = plan(i, durs[i], assets); t0 = starts[i]
            for q in all_shots[i]:
                if i == 0 and q["k"] == 0: continue
                e = whoosh() if q["tr"] in ("push", "flash") else thump(); p = int((t0 + q["t0"]) * SR); fx[p:p + len(e)] += e[:max(0, n - p)]
    env = np.convolve(np.abs(nar), np.ones(int(.12 * SR)) / int(.12 * SR), "same"); duck = 1 - .6 * np.clip(env * 12, 0, 1)
    mix = np.tanh((nar + music(total)[:n] * duck * 1.25 + fx) * 1.1) * .95
    pcm_to_wav((mix * 32767).astype(np.int16).tobytes(), "out/mix.wav")

    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", "out/mix.wav",
           "-c:v", "libx264", "-preset", "medium", "-crf", "24", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", "-shortest", "out/video.mp4"]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE); prev = None; gt = 0.0; thumb = False
    for i in range(N):
        sl = SL[i]; c = sl["c"]; D = durs[i]; ch = chunks(sl["speech"]); wts = np.array([len(x) + 2 for x in ch], float)
        cum = np.concatenate([[0], np.cumsum(wts)]) / wts.sum() * (len(narr[i]) / SR * 0.97); cache = {}
        tl = wrap(sl["title"], 104, W - 140 * S); big = [stroke_layer(l, 104, sw=12) for l in tl]
        top = pill(sl["title"], c[0], 50); badge = stroke_layer(sl["badge"], 150, fill=(255, 221, 64), sw=14)
        nfr = int(round(D * FPS))
        for fr in range(nfr):
            tt = fr / FPS; gtt = starts[i] + tt
            sh = next(q for q in reversed(all_shots[i]) if q["t0"] <= tt + 1e-6)
            if sh["kind"] == "clip" and not sh.get("started"):
                cl = sh["a"]; cl.start(random.Random(sh["k"]).uniform(0, max(0.0, cl.dur - sh["d"] - 0.5)), sh["d"]); sh["started"] = True
            lf = int(round((tt - sh["t0"]) * FPS)); nf = max(2, int(round(sh["d"] * FPS)))
            im = shot_frame(sh, lf, nf); raw = im
            if lf < 8 and sh["tr"] in ("punch", "shake"):
                pz = 1 + 0.18 * (1 - ease(lf / 8)); w2, h2 = W / pz, H / pz
                im = im.resize((W, H), Image.BILINEAR, box=((W - w2) / 2, (H - h2) / 2, (W + w2) / 2, (H + h2) / 2))
                if sh["tr"] == "shake":
                    r = random.Random(fr); amp = int(18 * S * (1 - lf / 8)); im = ImageChops.offset(im, r.randint(-amp, amp), r.randint(-amp, amp))
            elif lf < 6 and sh["tr"] == "push" and prev is not None:
                p = ease((lf + 1) / 6); cv = Image.new("RGB", (W, H)); cv.paste(prev, (-int(p * W), 0)); cv.paste(im, (int((1 - p) * W), 0)); im = cv
            elif lf < 4 and sh["tr"] == "flash":
                im = Image.blend(im, Image.new("RGB", (W, H), (255, 255, 255)), 0.7 * (1 - lf / 4))
            prev = raw
            im.paste((0, 0, 0), (0, 0), VIG)
            put(im, top, W / 2, 175 * S, scale=min(1, 0.6 + 0.4 * back(tt / .3)), alpha=min(1, tt / .15))
            if tt < 1.3:
                a = 1 if tt < 1.0 else max(0, (1.3 - tt) / .3); pp = back(tt / .35)
                for k, lay in enumerate(big): put(im, lay, W / 2, H * 0.36 + (k - (len(big) - 1) / 2) * 150 * S, scale=0.7 + .3 * pp, alpha=a)
                if i not in (0, N - 1) or True: put(im, badge, W / 2, H * 0.36 - (len(big) / 2 + 0.9) * 150 * S, scale=0.5 + .5 * pp, alpha=a)
            tc = tt - LEAD; ci = next((k for k in range(len(ch) - 1, -1, -1) if cum[k] <= tc), None)
            if ci is not None and tc < len(narr[i]) / SR + 0.4:
                if ci not in cache: cache[ci] = stroke_layer(ch[ci], 112, fill=(255, 221, 64) if ci % 2 else (255, 255, 255), sw=12, maxw=W - 90 * S)
                put(im, cache[ci], W / 2, H * 0.70, scale=0.75 + .25 * back((tc - cum[ci]) / .16), alpha=1)
            d = ImageDraw.Draw(im); gap = 44 * S
            for j in range(N):
                cx = W / 2 + (j - (N - 1) / 2) * gap; r = (11 if j == i else 7) * S; d.ellipse((cx - r, 92 * S - r, cx + r, 92 * S + r), fill=(255, 255, 255) if j <= i else (170, 170, 170))
            by = H - 70 * S; bw = W - 160 * S; d.rounded_rectangle((80 * S, by, 80 * S + bw, by + 14 * S), 7 * S, fill=(40, 40, 40))
            d.rounded_rectangle((80 * S, by, 80 * S + max(14 * S, bw * gtt / total), by + 14 * S), 7 * S, fill=tuple(c[0]))
            if i == 1 and not thumb and tt > 1.0: im.save("out/thumbnail.jpg", quality=90); thumb = True
            pr.stdin.write(np.asarray(im, dtype=np.uint8).tobytes())
        for q in all_shots[i]:
            if q["kind"] == "clip": q["a"].stop()
    pr.stdin.close(); rc = pr.wait(); log(f"ffmpeg exit {rc}")
    if rc: raise SystemExit("ffmpeg failed")
    cr = []
    for f in sorted(glob.glob("out/media/media-*/credits.txt")): cr += open(f).read().split("\n")
    cr = list(dict.fromkeys([x for x in cr if x]))
    desc = ep["yt_description"] + "\n\nNarration: Gemini 3.8 Flash TTS. AI-generated and stock visuals (credits below).\n" + "\n".join("• " + x for x in cr)[:3500] + "\n\n#Shorts #حقایق_جالب"
    json.dump({"title": ep["yt_title"][:95], "description": desc, "tags": ep.get("tags", [])[:15]}, open("out/meta.json", "w"), ensure_ascii=False, indent=1)
    open("out/script.txt", "w").write("\n\n".join(f"[{i}] {s['title']}\n{s['speech']}" for i, s in enumerate(SL)))


# ---------------------------------------------------------------- audio
def music(dur):
    n = int(dur * SR); out = np.zeros(n, np.float32); beat = 60 / 112.0; step = beat / 2
    ch = [(48, [0, 4, 7, 12]), (45, [0, 3, 7, 12]), (53, [0, 4, 7, 12]), (55, [0, 4, 7, 11])]; f = lambda m: 440 * 2 ** ((m - 69) / 12)
    def tone(fr, d, a):
        m = int(d * SR); t = np.arange(m) / SR; return a * np.exp(-t * 5) * np.minimum(1, t * 200) * (np.sin(2 * np.pi * fr * t) + .3 * np.sin(4 * np.pi * fr * t))
    i = 0; t0 = 0.0
    while t0 < dur:
        root, iv = ch[int(t0 / (beat * 8)) % 4]; s = int(t0 * SR); x = tone(f(root + 12 + iv[i % 4] + (12 if i % 8 in (5, 6) else 0)), .5, .10); out[s:s + len(x)] += x[:n - s]
        if i % 4 == 0: x = tone(f(root - 12), .8, .17); out[s:s + len(x)] += x[:n - s]
        if i % 2 == 1: m = int(.04 * SR); x = np.random.randn(m) * np.linspace(1, 0, m) * .03; out[s:s + m] += x[:n - s]
        i += 1; t0 += step
    fd = int(1.0 * SR); out[:fd] *= np.linspace(0, 1, fd); out[-fd:] *= np.linspace(1, 0, fd); return out.astype(np.float32)


def whoosh():
    m = int(.35 * SR); x = np.linspace(0, 1, m); return (np.convolve(np.random.randn(m), np.ones(8) / 8, "same") * np.sin(np.pi * x) ** 2 * .25).astype(np.float32)


def thump():
    m = int(.22 * SR); t = np.arange(m) / SR; return (np.sin(2 * np.pi * (140 - 90 * t / .22) * t) * np.exp(-t * 14) * .35).astype(np.float32)


def ding():
    m = int(.35 * SR); t = np.arange(m) / SR; return ((np.sin(2 * np.pi * 988 * t) + .6 * np.sin(2 * np.pi * 1480 * t)) * np.exp(-t * 9) * .13).astype(np.float32)


if __name__ == "__main__":
    main()
