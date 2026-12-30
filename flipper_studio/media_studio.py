"""Grafik- & Video-Studio: 128x64 1-Bit Flipper-Grafik.

- Prozedurale Szenen-Generatoren (Matrix, Delfin/Wellen, Herz/EKG, Raumschiff,
  Glitch-Skull, Equalizer, 3D-Würfel, Text-Banner) mit Multi-Frame-Animation.
- Upload-Konvertierung (PNG/JPG/WEBP/GIF, MP4/WebM per ffmpeg) mit Dithering.
- Export: XBM/C-Header, Flipper-.bm (CompressHeader + XBM, wie die Firmware),
  Animationspaket (.zip mit frame_N.bm + meta.txt + manifest.txt).
"""
from __future__ import annotations

import base64
import hashlib
import io
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageOps, ImageSequence

W, H = 128, 64
DITHERS = ("floyd", "ordered", "threshold")
MAX_FRAMES = 48

SCENES = {
    "matrix": "Cyberpunk-Matrix",
    "dolphin": "Delfin & Wellen",
    "heart": "Herz & EKG",
    "spaceship": "Raumschiff & Sterne",
    "skull": "Glitch-Skull",
    "equalizer": "Equalizer",
    "cube": "3D-Wireframe-Würfel",
    "banner": "Text-Banner",
}

_KEYWORDS = [
    ("dolphin", ("delfin", "delphin", "dolphin", "wal", "fisch", "welle", "meer", "ozean", "wave")),
    ("heart", ("herz", "heart", "liebe", "love", "ekg", "puls", "bpm")),
    ("skull", ("totenkopf", "skull", "schädel", "schaedel", "glitch", "tot")),
    ("spaceship", ("raumschiff", "spaceship", "rakete", "rocket", "stern", "star", "weltraum", "space", "flug")),
    ("equalizer", ("equalizer", "musik", "music", "sound", "audio", "bass", "beat")),
    ("cube", ("würfel", "wuerfel", "cube", "3d", "wireframe")),
    ("matrix", ("matrix", "cyber", "hacker", "regen", "rain", "code")),
    ("banner", ("banner", "laufschrift", "logo", "text", "schrift", "marquee")),
]


class MediaError(ValueError):
    pass


SUBJECTS = {"dolphin": 4, "heart": 4, "skull": 3, "spaceship": 4, "equalizer": 2, "cube": 3, "banner": 4}


def detect_scene(prompt: str) -> str:
    p = (prompt or "").lower()
    best, score = "matrix", 0
    for scene, words in _KEYWORDS:
        s = sum(1 for w in words if w in p)
        if scene != "matrix" and any(w in p for w in words[:SUBJECTS.get(scene, 1)]):
            s += 5  # konkretes Motiv schlägt Beiwerk wie "Matrix-Regen"
        if s > score:
            best, score = scene, s
    if score == 0 and re.search(r"[\"„“']([^\"„“”']{2,})[\"“”']", prompt or ""):
        return "banner"
    return best


def _seed(prompt: str, seed: int | None) -> int:
    if seed is not None:
        return int(seed) & 0xFFFFFFFF
    return int(hashlib.sha256((prompt or "").encode()).hexdigest()[:8], 16)


# ------------------------------------------------------------------ Font (5x7 aus font5x7)
def _text(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, fill: int = 255, scale: int = 1) -> int:
    from .font5x7 import glyph
    cx = x
    for ch in text:
        cols = glyph(ch)
        for cx2, col in enumerate(cols):
            for ry in range(7):
                if col & (1 << ry):
                    draw.rectangle([cx + cx2 * scale, y + ry * scale,
                                    cx + cx2 * scale + scale - 1, y + ry * scale + scale - 1], fill=fill)
        cx += 6 * scale
    return cx


def _text_width(text: str, scale: int = 1) -> int:
    return max(0, len(text) * 6 * scale - scale)


def _banner_text(prompt: str) -> str:
    m = re.search(r"[\"„“']([^\"„“”']{1,40})[\"“”']", prompt or "")
    if m:
        return m.group(1).strip().upper()
    words = [w for w in re.findall(r"[A-Za-zÄÖÜäöüß0-9]+", prompt or "")
             if w.lower() not in ("logo", "mit", "banner", "laufschrift", "text", "ein", "eine", "und", "with", "a")]
    return (" ".join(words[:3]) or "FLIPPER").upper()[:24]


# ------------------------------------------------------------------ Szenen
def _scene_matrix(t: float, f: int, n: int, rng: random.Random, prompt: str) -> Image.Image:
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    cols = W // 6
    state = random.Random(rng.randint(0, 1 << 30))
    for c in range(cols):
        speed = state.choice((0.6, 0.9, 1.2, 1.6))
        offset = state.uniform(0, 90)
        length = state.randint(4, 8)
        head = (offset + t * speed * 80) % (H + length * 8) - length * 8
        for k in range(length):
            y = int(head - k * 8)
            if -8 < y < H:
                ch = chr(state.randint(33, 90) + (f if k == 0 else 0) % 7)
                val = 255 if k == 0 else max(60, 210 - k * 28)
                _text(d, c * 6, y, ch, val)
    return img


def _dolphin_shape(d: ImageDraw.ImageDraw, cx: float, cy: float, tail: float, fill: int = 255) -> None:
    body = [(cx - 22, cy), (cx - 16, cy - 6), (cx - 4, cy - 9), (cx + 10, cy - 7), (cx + 20, cy - 2),
            (cx + 24, cy + 1), (cx + 18, cy + 3), (cx + 6, cy + 6), (cx - 8, cy + 5), (cx - 17, cy + 3)]
    d.polygon(body, fill=fill)
    # Rückenflosse
    d.polygon([(cx - 4, cy - 8), (cx + 2, cy - 16), (cx + 6, cy - 7)], fill=fill)
    # Schwanzflosse (schlägt)
    ty = cy + tail * 5
    d.polygon([(cx - 20, cy), (cx - 30, ty - 7), (cx - 27, ty), (cx - 30, ty + 7)], fill=fill)
    # Brustflosse
    d.polygon([(cx + 4, cy + 4), (cx + 1, cy + 11), (cx + 9, cy + 5)], fill=fill)
    # Auge
    d.ellipse([cx + 15, cy - 4, cx + 17, cy - 2], fill=0)


def _scene_dolphin(t: float, f: int, n: int, rng: random.Random, prompt: str) -> Image.Image:
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    horizon = 44
    # Matrix-Regen dezent im Hintergrund, wenn erwähnt
    if any(k in (prompt or "").lower() for k in ("matrix", "cyber", "regen")):
        bg = _scene_matrix(t, f, n, rng, prompt).point(lambda v: 110 if v > 120 else 0)
        img.paste(bg, (0, 0))
        d = ImageDraw.Draw(img)
    jump = math.sin(t * math.tau)
    cx = 30 + t * 70
    cy = horizon - 6 - max(0.0, jump) * 16
    tail = math.sin(t * math.tau * 2)
    _dolphin_shape(d, cx, cy, tail)
    # Gischt beim Eintauchen
    if jump < -0.6:
        for i in range(6):
            sx = cx - 26 + i * 9
            sy = horizon - 4 - ((f * 3 + i * 5) % 9)
            d.point((sx, sy), fill=255)
            d.point((sx + 1, sy - 1), fill=200)
    # Wellen
    for layer, (amp, wl, spd, y0) in enumerate(((3, 18, 1.0, horizon), (2, 12, -1.4, horizon + 8), (2, 9, 0.8, horizon + 15))):
        pts = []
        for x in range(0, W + 1, 2):
            pts.append((x, y0 + amp * math.sin((x / wl) * math.tau + t * math.tau * spd)))
        d.line(pts, fill=255 if layer == 0 else 170, width=1)
    return img


def _heart_points(cx: float, cy: float, s: float) -> list[tuple[float, float]]:
    pts = []
    for i in range(60):
        a = i / 60 * math.tau
        x = 16 * math.sin(a) ** 3
        y = 13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a)
        pts.append((cx + x * s, cy - y * s))
    return pts


def _scene_heart(t: float, f: int, n: int, rng: random.Random, prompt: str) -> Image.Image:
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    beat = max(0.0, math.sin(t * math.tau * 2)) ** 6
    s = 1.25 + 0.22 * beat
    d.polygon(_heart_points(34, 32, s), fill=255)
    # Glanz
    d.arc([22, 20, 34, 32], 180, 260, fill=0, width=2)
    # EKG-Linie
    base = 36
    pts = []
    shift = t * 60
    for x in range(66, W - 2):
        ph = ((x + shift) % 30) / 30
        y = base
        if 0.35 < ph < 0.42:
            y = base - 4
        elif 0.47 < ph < 0.5:
            y = base + 5
        elif 0.5 <= ph < 0.56:
            y = base - 20
        elif 0.56 <= ph < 0.6:
            y = base + 8
        elif 0.68 < ph < 0.8:
            y = base - 6 * math.sin((ph - 0.68) / 0.12 * math.pi)
        pts.append((x, y))
    d.line(pts, fill=255, width=1)
    bpm = 60 + int(beat * 20)
    _text(d, 70, 52, f"{bpm} BPM")
    return img


def _scene_spaceship(t: float, f: int, n: int, rng: random.Random, prompt: str) -> Image.Image:
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    st = random.Random(rng.randint(0, 1 << 30))
    for i in range(46):
        sx = st.uniform(0, W)
        sy = st.uniform(0, H)
        depth = st.choice((1, 2, 3))
        x = (sx - t * depth * 40) % W
        if depth == 3:
            d.line([(x, sy), (x + 3, sy)], fill=255)
        else:
            d.point((x, sy), fill=120 + depth * 50)
    # Planet
    px = (W + 20 - t * 25) % (W + 40) - 20
    d.ellipse([px - 9, 8, px + 9, 26], outline=200)
    d.arc([px - 14, 14, px + 14, 21], 0, 360, fill=140)
    cy = 38 + math.sin(t * math.tau) * 5
    cx = 52
    d.polygon([(cx + 26, cy), (cx + 8, cy - 7), (cx - 14, cy - 6), (cx - 18, cy), (cx - 14, cy + 6), (cx + 8, cy + 7)], fill=255)
    d.polygon([(cx - 6, cy - 6), (cx - 16, cy - 15), (cx - 18, cy - 6)], fill=255)
    d.polygon([(cx - 6, cy + 6), (cx - 16, cy + 15), (cx - 18, cy + 6)], fill=255)
    d.ellipse([cx + 6, cy - 3, cx + 13, cy + 3], fill=0)
    flame = 8 + (f % 3) * 4
    d.polygon([(cx - 18, cy - 3), (cx - 18 - flame, cy), (cx - 18, cy + 3)], fill=230)
    return img


def _skull_base() -> Image.Image:
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    cx = 64
    d.ellipse([cx - 20, 6, cx + 20, 44], fill=255)
    d.rounded_rectangle([cx - 13, 36, cx + 13, 56], radius=4, fill=255)
    d.ellipse([cx - 14, 20, cx - 3, 32], fill=0)
    d.ellipse([cx + 3, 20, cx + 14, 32], fill=0)
    d.polygon([(cx, 33), (cx - 4, 41), (cx + 4, 41)], fill=0)
    for i in range(-2, 3):
        d.line([(cx + i * 5, 46), (cx + i * 5, 56)], fill=0)
    d.line([(cx - 12, 50), (cx + 12, 50)], fill=0)
    return img


def _scene_skull(t: float, f: int, n: int, rng: random.Random, prompt: str) -> Image.Image:
    base = _skull_base()
    img = Image.new("L", (W, H), 0)
    g = random.Random(rng.randint(0, 1 << 30) + f)
    img.paste(base, (0, 0))
    # Glitch: horizontale Streifen verschieben
    for _ in range(g.randint(2, 5)):
        y0 = g.randint(0, H - 6)
        hgt = g.randint(2, 7)
        dx = g.randint(-9, 9)
        strip = base.crop((0, y0, W, y0 + hgt))
        img.paste(0, (0, y0, W, y0 + hgt))
        img.paste(strip, (dx, y0))
    d = ImageDraw.Draw(img)
    # RGB-Split-Andeutung: versetzte Kontur
    if f % 2 == 0:
        ghost = base.point(lambda v: 120 if v > 128 else 0)
        img = Image.composite(Image.new("L", (W, H), 120), img, ghost.point(lambda v: 255 if v and False else 0))
    for _ in range(g.randint(3, 8)):
        y = g.randint(0, H - 1)
        x = g.randint(0, W - 10)
        d.line([(x, y), (x + g.randint(4, 20), y)], fill=g.choice((90, 160, 255)))
    _text(d, 4, 4, "GLITCH")
    _text(d, W - 4 - _text_width("0xF1"), 54, "0xF1")
    return img


def _scene_equalizer(t: float, f: int, n: int, rng: random.Random, prompt: str) -> Image.Image:
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    bars = 16
    bw = W // bars
    st = random.Random(rng.randint(0, 1 << 30))
    phases = [st.uniform(0, math.tau) for _ in range(bars)]
    speeds = [st.choice((1, 2, 3)) for _ in range(bars)]
    for i in range(bars):
        v = 0.5 + 0.35 * math.sin(t * math.tau * speeds[i] + phases[i]) + 0.15 * math.sin(t * math.tau * 5 + i)
        hgt = int(max(3, min(50, v * 52)))
        x0 = i * bw + 1
        for y in range(H - 4, H - 4 - hgt, -3):
            d.rectangle([x0, y - 1, x0 + bw - 3, y], fill=255)
        peak = int(H - 6 - hgt - 2)
        d.line([(x0, peak), (x0 + bw - 3, peak)], fill=200)
    d.line([(0, H - 2), (W, H - 2)], fill=255)
    return img


def _scene_cube(t: float, f: int, n: int, rng: random.Random, prompt: str) -> Image.Image:
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    ay = t * math.tau
    ax = 0.5 + 0.3 * math.sin(t * math.tau)
    verts = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    proj = []
    for x, y, z in verts:
        x, z = x * math.cos(ay) + z * math.sin(ay), -x * math.sin(ay) + z * math.cos(ay)
        y, z = y * math.cos(ax) - z * math.sin(ax), y * math.sin(ax) + z * math.cos(ax)
        k = 3.2 / (3.2 + z)
        proj.append((64 + x * 20 * k, 32 + y * 20 * k))
    for i in range(8):
        for j in range(i + 1, 8):
            diff = sum(1 for a, b in zip(verts[i], verts[j]) if a != b)
            if diff == 1:
                d.line([proj[i], proj[j]], fill=255, width=1)
    for p in proj:
        d.rectangle([p[0] - 1, p[1] - 1, p[0] + 1, p[1] + 1], fill=255)
    # Boden-Raster
    for i in range(0, W + 1, 16):
        d.line([(i, 60), (64 + (i - 64) * 0.4, 56)], fill=70)
    _text(d, 3, 3, "3D")
    return img


def _scene_banner(t: float, f: int, n: int, rng: random.Random, prompt: str) -> Image.Image:
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    text = _banner_text(prompt)
    scale = 2 if _text_width(text, 2) <= W - 12 else 1
    tw = _text_width(text, scale)
    d.rounded_rectangle([2, 2, W - 3, H - 3], radius=4, outline=255)
    d.rounded_rectangle([5, 5, W - 6, H - 6], radius=3, outline=140)
    if tw <= W - 14:
        x = (W - tw) // 2
    else:
        span = tw + W
        x = int(W - t * span)
    y = (H - 7 * scale) // 2 - 3
    _text(d, x, y, text, 255, scale)
    # Lauflicht-Punkte unten
    for i in range(10):
        px = 12 + i * 11
        on = (i + f) % 3 == 0
        d.rectangle([px, H - 12, px + 3, H - 10], fill=255 if on else 80)
    return img


_GENERATORS = {
    "matrix": _scene_matrix,
    "dolphin": _scene_dolphin,
    "heart": _scene_heart,
    "spaceship": _scene_spaceship,
    "skull": _scene_skull,
    "equalizer": _scene_equalizer,
    "cube": _scene_cube,
    "banner": _scene_banner,
}

_ANIMATED_DEFAULT = {"matrix", "dolphin", "heart", "spaceship", "skull", "equalizer", "cube", "banner"}


# ------------------------------------------------------------------ Dithering / Konvertierung
_BAYER4 = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]


def _fit(img: Image.Image) -> Image.Image:
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(bg, img)
    img = img.convert("L")
    return ImageOps.fit(img, (W, H), method=Image.Resampling.LANCZOS)


def dither(img: Image.Image, method: str = "floyd", contrast: float = 1.0, invert: bool = False,
           threshold: int = 128) -> list[list[int]]:
    """Graustufenbild -> 128x64 Pixel (1 = dunkler Flipper-Pixel)."""
    method = (method or "floyd").lower()
    if method not in DITHERS:
        raise MediaError(f"Unbekanntes Dithering '{method}'. Erlaubt: {', '.join(DITHERS)}")
    g = _fit(img)
    if contrast and abs(contrast - 1.0) > 1e-3:
        g = ImageEnhance.Contrast(g).enhance(float(contrast))
    if method == "floyd":
        bw = g.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
        white = [[1 if bw.getpixel((x, y)) else 0 for x in range(W)] for y in range(H)]
    elif method == "ordered":
        white = []
        for y in range(H):
            row = []
            for x in range(W):
                thr = (_BAYER4[y % 4][x % 4] + 0.5) * 16
                row.append(1 if g.getpixel((x, y)) > thr else 0)
            white.append(row)
    else:
        white = [[1 if g.getpixel((x, y)) >= threshold else 0 for x in range(W)] for y in range(H)]
    # Weiß im Bild = Hintergrund (orange), Schwarz = gezeichneter Pixel.
    px = [[0 if v else 1 for v in row] for row in white]
    if invert:
        px = [[1 - v for v in row] for row in px]
    return px


def _scene_to_pixels(img: Image.Image) -> list[list[int]]:
    # Szenen sind hell auf schwarz gezeichnet -> hell = Flipper-Pixel.
    return [[1 if img.getpixel((x, y)) >= 96 else 0 for x in range(W)] for y in range(H)]


def pixels_to_image(px: list[list[int]]) -> Image.Image:
    img = Image.new("1", (W, H), 1)
    for y in range(H):
        for x in range(W):
            if px[y][x]:
                img.putpixel((x, y), 0)
    return img


def pixels_png_b64(px: list[list[int]], scale: int = 1) -> str:
    img = pixels_to_image(px).convert("L")
    if scale > 1:
        img = img.resize((W * scale, H * scale), Image.Resampling.NEAREST)
    b = io.BytesIO()
    img.save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


def invert_pixels(frames: list[list[list[int]]]) -> list[list[list[int]]]:
    return [[[1 - v for v in row] for row in fr] for fr in frames]


# ------------------------------------------------------------------ Generierung
def _animate_image(im: Image.Image, n: int, dither_mode: str = "floyd") -> list[list[list[int]]]:
    """Erzeugt aus einem KI-Bild 1..n 128x64 1-Bit-Frames (bei n>1 sanfter Zoom/Pan-Loop)."""
    if n <= 1:
        return [dither(im, dither_mode, contrast=1.15)]
    src = im.convert("RGB")
    sw, sh = src.size
    frames_out = []
    for f in range(n):
        phase = math.sin(2 * math.pi * f / n)
        zoom = 1.0 + 0.06 * (0.5 + 0.5 * phase)
        cw, ch = max(32, int(sw / zoom)), max(16, int(sh / zoom))
        dx = int((sw - cw) * (0.5 + 0.18 * math.cos(2 * math.pi * f / n)))
        dy = int((sh - ch) * 0.5)
        crop = src.crop((max(0, dx), max(0, dy), min(sw, dx + cw), min(sh, dy + ch)))
        frames_out.append(dither(crop, dither_mode, contrast=1.15))
    return frames_out


def generate(prompt: str = "", kind: str = "auto", scene: str = "", frames: int | None = None,
             seed: int | None = None, use_ai: bool = False, provider: str | None = None,
             dither_mode: str = "floyd") -> dict:
    prompt = (prompt or "").strip()
    scene = (scene or "").strip().lower()
    kind = (kind or "auto").lower()
    if kind == "auto":
        animated = bool(frames and int(frames) > 1) or any(
            k in prompt.lower() for k in ("video", "anim", "bewegt", "läuft", "fliegt", "schwimmt", "puls", "glitch"))
        n = int(frames) if frames else (12 if animated else 1)
    elif kind in ("video", "animation", "anim"):
        n = int(frames) if frames else 16
    else:
        n = 1
    n = max(1, min(MAX_FRAMES, n))
    s = _seed(prompt, seed)

    ai_info = None
    # Echte KI-Bildgenerierung, wenn use_ai aktiv und kein festes prozedurales Preset erzwungen wurde
    if use_ai and not scene and prompt:
        from . import providers
        try:
            img_res = providers.generate_image(prompt, provider=provider, timeout=60.0)
            im = Image.open(io.BytesIO(img_res["bytes"]))
            im.load()
            out = _animate_image(im, n, dither_mode=dither_mode)
            return {
                "ok": True, "scene": "ai_image",
                "scene_label": f"KI-Bild ({img_res['label']})",
                "prompt": prompt, "seed": s,
                "frames": out, "frame_count": len(out), "fps": 8 if len(out) > 1 else 1,
                "width": W, "height": H,
                "engine": f"KI-Bild ({img_res['label']} · {img_res['model']}) -> 1-Bit",
                "ai": {"provider": img_res["provider"], "model": img_res["model"], "mode": "image"},
            }
        except Exception as e:
            ai_info = {"error": str(e)[:200]}
            # Sekundärer KI-Versuch: Szene per Chat-Modell wählen
            sc_try = _ai_scene(prompt, provider)
            if sc_try and sc_try.get("scene") in SCENES:
                scene = sc_try["scene"]
                ai_info["scene"] = scene

    if scene not in SCENES:
        scene = detect_scene(prompt)
    rng = random.Random(s)
    gen = _GENERATORS[scene]
    out = []
    for f in range(n):
        t = f / n if n > 1 else 0.0
        out.append(_scene_to_pixels(gen(t, f, n, rng, prompt)))
    engine = "Prozedural (Fallback)" if (use_ai and ai_info and ai_info.get("error")) else "Prozedural (lokal)"
    return {
        "ok": True, "scene": scene, "scene_label": SCENES[scene], "prompt": prompt, "seed": s,
        "frames": out, "frame_count": n, "fps": 8 if n > 1 else 1, "width": W, "height": H,
        "engine": engine,
        "ai": ai_info,
    }


def _ai_scene(prompt: str, provider: str | None) -> dict | None:
    """Optional: KI wählt Szene/Parameter. Fehler -> None (lokaler Fallback)."""
    from . import providers
    pid = provider or providers.active_provider()
    if not pid:
        return None
    try:
        import json
        r = providers.chat([{"role": "user", "content": prompt}], system=(
            "Wähle für eine 128x64 Flipper-Zero-Grafik die passende Szene. Antworte nur mit JSON: "
            "{\"scene\": eine von " + ", ".join(SCENES) + "} ."), provider=pid, timeout=40)
        m = re.search(r"\{.*\}", r["text"], re.S)
        data = json.loads(m.group(0)) if m else {}
        return {"provider": pid, "scene": str(data.get("scene", "")).lower()}
    except Exception as e:
        return {"provider": pid, "error": str(e)[:200]}


# ------------------------------------------------------------------ Upload
VIDEO_EXT = (".mp4", ".webm", ".mov", ".mkv", ".avi")


def convert_upload(data: bytes, filename: str = "", dither_mode: str = "floyd", contrast: float = 1.0,
                   invert: bool = False, fps: int = 8, max_frames: int = 32, threshold: int = 128) -> dict:
    if not data:
        raise MediaError("Leere Datei.")
    fps = max(2, min(15, int(fps or 8)))
    max_frames = max(1, min(MAX_FRAMES, int(max_frames or 32)))
    ext = Path(filename or "").suffix.lower()
    frames: list[list[list[int]]] = []
    source = "bild"
    if ext in VIDEO_EXT or data[4:8] == b"ftyp" or data[:4] == b"\x1aE\xdf\xa3":
        ff = shutil.which("ffmpeg")
        if not ff:
            raise MediaError("Video-Upload benötigt ffmpeg, das hier nicht installiert ist. Bitte GIF, PNG oder JPG hochladen.")
        source = "video"
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / ("in" + (ext or ".mp4"))
            src.write_bytes(data)
            proc = subprocess.run([ff, "-v", "error", "-i", str(src), "-vf",
                                   f"fps={fps},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}",
                                   "-frames:v", str(max_frames), str(Path(td) / "f_%03d.png")],
                                  capture_output=True, timeout=120)
            files = sorted(Path(td).glob("f_*.png"))
            if proc.returncode != 0 or not files:
                raise MediaError("ffmpeg konnte das Video nicht lesen: " + proc.stderr.decode(errors="replace")[-200:])
            for fp in files:
                with Image.open(fp) as im:
                    frames.append(dither(im, dither_mode, contrast, invert, threshold))
    else:
        try:
            im = Image.open(io.BytesIO(data))
            im.load()
        except Exception:
            raise MediaError("Datei konnte nicht als Bild gelesen werden (PNG, JPG, WEBP, GIF oder MP4/WebM).")
        if getattr(im, "is_animated", False):
            source = "gif"
            seq = [fr.copy() for fr in ImageSequence.Iterator(im)]
            step = max(1, round((1000 / fps) / max(20, seq[0].info.get("duration", 100) or 100))) if len(seq) > max_frames else 1
            seq = seq[::step][:max_frames]
            for fr in seq:
                frames.append(dither(fr.convert("RGBA"), dither_mode, contrast, invert, threshold))
        else:
            frames.append(dither(im, dither_mode, contrast, invert, threshold))
    return {"ok": True, "frames": frames, "frame_count": len(frames), "fps": fps if len(frames) > 1 else 1,
            "source": source, "filename": filename, "dither": dither_mode, "width": W, "height": H,
            "scene": "upload", "scene_label": f"Upload: {filename or source}"}


# ------------------------------------------------------------------ Export
def _check_frames(frames) -> list[list[list[int]]]:
    if not isinstance(frames, list) or not frames:
        raise MediaError("Keine Frames übergeben.")
    out = []
    for fr in frames[:MAX_FRAMES * 2]:
        if len(fr) != H or any(len(r) != W for r in fr):
            raise MediaError("Jeder Frame muss 128x64 Pixel haben.")
        out.append([[1 if v else 0 for v in r] for r in fr])
    return out


def to_xbm_bytes(px: list[list[int]]) -> bytes:
    """XBM: LSB zuerst, gesetztes Bit = gezeichneter (dunkler) Pixel."""
    out = bytearray()
    for y in range(H):
        for bx in range(0, W, 8):
            b = 0
            for i in range(8):
                if px[y][bx + i]:
                    b |= 1 << i
            out.append(b)
    return bytes(out)


def to_bm(px: list[list[int]]) -> bytes:
    """Flipper .bm: unkomprimiert = 0x00 + XBM-Daten (CompressHeader, is_compressed=0)."""
    return b"\x00" + to_xbm_bytes(px)


def to_c_header(frames: list[list[list[int]]], name: str = "flipper_gfx") -> str:
    name = re.sub(r"[^A-Za-z0-9_]+", "_", name or "flipper_gfx").strip("_") or "flipper_gfx"
    lines = [f"// Flipper Zero 128x64 1-Bit Grafik, XBM (LSB first), {len(frames)} Frame(s)",
             "#pragma once", "#include <stdint.h>", "",
             f"#define {name}_width 128", f"#define {name}_height 64",
             f"#define {name}_frames {len(frames)}", ""]
    for i, fr in enumerate(frames):
        data = to_xbm_bytes(fr)
        sym = f"{name}_{i}" if len(frames) > 1 else name
        lines.append(f"static const uint8_t {sym}[] = {{")
        for k in range(0, len(data), 16):
            lines.append("    " + ", ".join(f"0x{b:02x}" for b in data[k:k + 16]) + ",")
        lines.append("};")
        lines.append("")
    if len(frames) > 1:
        lines.append(f"static const uint8_t* const {name}[{len(frames)}] = {{")
        lines.append("    " + ", ".join(f"{name}_{i}" for i in range(len(frames))) + ",")
        lines.append("};")
    return "\n".join(lines) + "\n"


def safe_name(name: str, default: str = "studio_anim") -> str:
    n = re.sub(r"[^A-Za-z0-9_-]+", "_", (name or "").strip()).strip("_")
    return (n or default)[:32]


def meta_txt(frame_count: int, fps: int) -> str:
    order = " ".join(str(i) for i in range(frame_count))
    return ("Filetype: Flipper Animation\nVersion: 1\n\nWidth: 128\nHeight: 64\n"
            f"Passive frames: {frame_count}\nActive frames: 0\nFrames order: {order}\n"
            f"Active cycles: 0\nFrame rate: {max(1, int(fps))}\nDuration: 3600\nActive cooldown: 0\n\n"
            "Bubble slots: 0\n")


def manifest_entry(name: str) -> str:
    return f"Name: {name}\nMin butthurt: 0\nMax butthurt: 14\nMin level: 1\nMax level: 30\nWeight: 5\n"


def manifest_txt(name: str) -> str:
    return "Filetype: Flipper Animation Manifest\nVersion: 1\n\n" + manifest_entry(name)


def merge_manifest(existing: str, name: str) -> str:
    """Ergänzt oder aktualisiert einen Animations-Eintrag in /ext/dolphin/manifest.txt,
    ohne bestehende Dolphin-Animationen zu überschreiben."""
    header = "Filetype: Flipper Animation Manifest\nVersion: 1\n"
    if not existing or "Filetype: Flipper Animation Manifest" not in existing:
        return manifest_txt(name)
    # In Blöcke ab "Name:" aufteilen
    parts = re.split(r"(?m)(?=^Name:\s*)", existing)
    head = parts[0].strip() or header.strip()
    blocks = [b.strip() for b in parts[1:] if b.strip()]
    new_block = manifest_entry(name).strip()
    replaced = False
    out_blocks = []
    for b in blocks:
        m = re.match(r"^Name:\s*(\S+)", b)
        if m and m.group(1) == name:
            out_blocks.append(new_block)
            replaced = True
        else:
            out_blocks.append(b)
    if not replaced:
        out_blocks.append(new_block)
    return head + "\n\n" + "\n\n".join(out_blocks) + "\n"


def animation_files(frames, name: str = "studio_anim", fps: int = 8) -> dict[str, bytes]:
    frames = _check_frames(frames)
    name = safe_name(name)
    files = {f"dolphin/{name}/frame_{i}.bm": to_bm(fr) for i, fr in enumerate(frames)}
    files[f"dolphin/{name}/meta.txt"] = meta_txt(len(frames), fps).encode()
    files["dolphin/manifest.txt"] = manifest_txt(name).encode()
    return files


def animation_zip(frames, name: str = "studio_anim", fps: int = 8) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for path, data in animation_files(frames, name, fps).items():
            z.writestr(path, data)
    return b.getvalue()


def upload_to_flipper(frames, name: str = "studio_anim", fps: int = 8, target: str = "dolphin") -> dict:
    from . import actions
    from .manager import get_manager
    frames = _check_frames(frames)
    name = safe_name(name)
    m = get_manager()
    written = []
    if target == "assets":
        base = f"/ext/apps_data/flipper_studio/{name}"
        actions._ensure_dir(m, "/ext/apps_data")
        actions._ensure_dir(m, "/ext/apps_data/flipper_studio")
        actions._ensure_dir(m, base)
        for i, fr in enumerate(frames):
            p = f"{base}/frame_{i}.bm"
            m.active.storage_write(p, to_bm(fr))
            written.append(p)
        m.active.storage_write(f"{base}/meta.txt", meta_txt(len(frames), fps))
        written.append(f"{base}/meta.txt")
    else:
        actions._ensure_dir(m, "/ext/dolphin")
        existing_manifest = ""
        try:
            existing_manifest = m.active.storage_read("/ext/dolphin/manifest.txt").decode("utf-8", "replace")
        except Exception:
            existing_manifest = ""
        files_map = animation_files(frames, name, fps)
        files_map["dolphin/manifest.txt"] = merge_manifest(existing_manifest, name).encode("utf-8")
        for path, data in files_map.items():
            full = "/ext/" + path
            parent = full.rsplit("/", 1)[0]
            actions._ensure_dir(m, parent)
            m.active.storage_write(full, data)
            written.append(full)
    return {**actions._mode(m), "ok": True, "name": name, "files": written, "frame_count": len(frames),
            "message": (f"{len(written)} Dateien nach {written[0].rsplit('/', 1)[0]}/ geschrieben"
                        + (" (VM-Sandbox)" if m.is_sandbox else ""))}


def scenes() -> dict:
    return {"scenes": [{"id": k, "label": v} for k, v in SCENES.items()],
            "dithers": [{"id": "floyd", "label": "Floyd-Steinberg"}, {"id": "ordered", "label": "Ordered"},
                        {"id": "threshold", "label": "Threshold"}],
            "ffmpeg": shutil.which("ffmpeg") is not None}


def from_bm(data: bytes) -> list[list[int]]:
    """Dekodiert ein unkomprimiertes Flipper-.bm (0x00 + 1024 Byte XBM) in 128x64 Pixel."""
    if len(data) < 1025 or data[0] != 0:
        raise MediaError("Nur unkomprimierte 128x64-.bm-Dateien können geladen werden.")
    raw = data[1:1025]
    px = [[0] * W for _ in range(H)]
    idx = 0
    for y in range(H):
        for bx in range(0, W, 8):
            b = raw[idx]
            idx += 1
            for bit in range(8):
                if b & (1 << bit):
                    px[y][bx + bit] = 1
    return px


def list_library() -> dict:
    """Listet gespeicherte Animationen auf der Flipper-/Sandbox-SD (/ext/dolphin und /ext/apps_data/flipper_studio)."""
    from .manager import get_manager
    m = get_manager()
    items = []
    for root_dir in ("/ext/dolphin", "/ext/apps_data/flipper_studio"):
        try:
            entries = m.active.storage_list(root_dir)
        except Exception:
            continue
        for e in entries:
            if e.get("type") != "dir":
                continue
            folder = f"{root_dir}/{e['name']}"
            try:
                sub = m.active.storage_list(folder)
            except Exception:
                continue
            bms = sorted([x["name"] for x in sub if x.get("name", "").endswith(".bm")],
                         key=lambda fn: int(re.search(r"(\d+)", fn).group(1)) if re.search(r"(\d+)", fn) else 0)
            if bms:
                items.append({"name": e["name"], "path": folder, "frames": len(bms),
                              "target": "dolphin" if root_dir.endswith("dolphin") else "assets"})
    return {"ok": True, "items": items}


def load_from_library(path: str) -> dict:
    from .manager import get_manager
    if not path or not (path.startswith("/ext/dolphin/") or path.startswith("/ext/apps_data/flipper_studio/")):
        raise MediaError("Ungültiger Bibliothekspfad.")
    m = get_manager()
    sub = m.active.storage_list(path)
    bms = sorted([x["name"] for x in sub if x.get("name", "").endswith(".bm")],
                 key=lambda fn: int(re.search(r"(\d+)", fn).group(1)) if re.search(r"(\d+)", fn) else 0)
    if not bms:
        raise MediaError("Keine .bm-Frames in diesem Ordner gefunden.")
    frames = [from_bm(m.active.storage_read(f"{path}/{fn}")) for fn in bms[:MAX_FRAMES]]
    fps = 8
    try:
        mt = m.active.storage_read(f"{path}/meta.txt").decode("utf-8", "replace")
        fm = re.search(r"Frame rate:\s*(\d+)", mt)
        if fm:
            fps = max(1, min(20, int(fm.group(1))))
    except Exception:
        pass
    name = path.rstrip("/").rsplit("/", 1)[-1]
    return {"ok": True, "name": name, "path": path, "frames": frames, "frame_count": len(frames),
            "fps": fps if len(frames) > 1 else 1, "width": W, "height": H,
            "scene": "library", "scene_label": f"Bibliothek: {name}", "engine": "SD-Bibliothek"}
