"""Draw the branded Snow Report: a vertical Reel (MP4) and a Story (PNG).

Both are 1080x1920. Text stays inside Instagram's safe zones (the top ~220 px
and bottom ~420 px of a Reel sit under Instagram's own buttons and caption).

Frames are drawn with Pillow and piped to ffmpeg (from imageio-ffmpeg, so no
system install is needed).
"""

from __future__ import annotations

import math
import random
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..config import ROOT
from .data import AreaReport, Report

W, H = 1080, 1920
FPS = 30
FONT_DIR = ROOT / "assets" / "fonts"
LOGO = ROOT / "site" / "logo.png"

BG_TOP = (9, 13, 19)
BG_BOTTOM = (20, 30, 44)
PANEL = (22, 30, 41)
INK = (238, 242, 247)
MUTED = (154, 166, 181)
BRAND = (215, 38, 30)
SNOW = (92, 155, 255)
SNOW_DIM = (58, 90, 140)
RIDGE_FAR = (27, 39, 56)
RIDGE_NEAR = (34, 49, 70)

AVY_COLORS = {  # Avalanche Canada danger scale colours
    "low": (82, 186, 74), "moderate": (255, 242, 0), "considerable": (247, 148, 30),
    "high": (237, 28, 36), "extreme": (35, 31, 32),
}

LEFT, RIGHT = 70, 930          # Reel content margins (right side has Instagram's buttons)


@lru_cache(maxsize=None)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    files = {"display": "BarlowCondensed-ExtraBold.ttf", "display2": "BarlowCondensed-SemiBold.ttf",
             "body": "Inter-Medium.ttf", "bold": "Inter-Bold.ttf"}
    return ImageFont.truetype(str(FONT_DIR / files[name]), size)


def ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def fmt_cm(v: float | None) -> str:
    if v is None:
        return "–"
    return str(int(round(v)))


def fit(text: str, name: str, max_size: int, width: int) -> ImageFont.FreeTypeFont:
    size = max_size
    while size > 20 and font(name, size).getlength(text) > width:
        size -= 4
    return font(name, size)


def wrap(text: str, f: ImageFont.FreeTypeFont, width: int, max_lines: int = 3) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if f.getlength(trial) <= width:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and f.getlength(last + "…") > width:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = last.rstrip(",.;:") + "…"
    return lines


# ---------------------------------------------------------------------------
# Backdrop


def _ridge(rng: random.Random, base: float, rough: float, step: int = 12) -> list[tuple[float, float]]:
    pts, y = [], base
    for x in range(0, W + step, step):
        y += rng.uniform(-rough, rough)
        y = min(max(y, base - 160), base + 80)
        pts.append((x, y))
    return pts + [(W, H), (0, H)]


@lru_cache(maxsize=4)
def backdrop(seed: int = 7) -> Image.Image:
    img = Image.new("RGB", (W, H), BG_TOP)
    px = ImageDraw.Draw(img)
    for y in range(H):
        a = y / H
        px.line([(0, y), (W, y)], fill=tuple(int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * a) for i in range(3)))
    rng = random.Random(seed)
    px.polygon(_ridge(rng, 1560, 22), fill=RIDGE_FAR)
    px.polygon(_ridge(rng, 1700, 26), fill=RIDGE_NEAR)
    # Brand stripe along the left edge.
    px.rectangle([0, 0, 10, H], fill=BRAND)
    return img


class Snowfall:
    """Deterministic falling snow so every render of the same data is identical."""

    def __init__(self, n: int = 140, seed: int = 3):
        rng = random.Random(seed)
        self.flakes = [(rng.uniform(0, W), rng.uniform(0, H), rng.uniform(1.5, 5), rng.uniform(40, 140),
                        rng.uniform(0, 6.28)) for _ in range(n)]

    def draw(self, d: ImageDraw.ImageDraw, t: float, alpha: int = 160):
        for x0, y0, r, speed, ph in self.flakes:
            y = (y0 + speed * t) % (H + 20) - 10
            x = (x0 + 18 * math.sin(t * 0.8 + ph)) % W
            d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, int(alpha * (r / 5))))


def wordmark(img: Image.Image, x: int, y: int, size: int = 44) -> int:
    """'DEEPLINE THROTTLE' with the red box, like the dashboard header. Returns the right edge."""
    d = ImageDraw.Draw(img)
    if LOGO.exists():
        try:
            logo = Image.open(LOGO).convert("RGBA")
            h = int(size * 1.3)
            logo = logo.resize((int(logo.width * h / logo.height), h))
            img.paste(logo, (x, y - int(size * 0.15)), logo)
            x += logo.width + 14
        except OSError:
            pass
    f = font("display", size)
    d.text((x, y), "DEEPLINE", font=f, fill=INK)
    x2 = x + int(f.getlength("DEEPLINE")) + 8
    tw = int(f.getlength("THROTTLE"))
    d.rounded_rectangle([x2, y - 2, x2 + tw + 16, y + int(size * 1.02)], radius=4, fill=BRAND)
    d.text((x2 + 8, y), "THROTTLE", font=f, fill=(255, 255, 255))
    return x2 + tw + 16


def tag(d: ImageDraw.ImageDraw, x: int, y: int, text: str, size: int = 34, fill=BRAND, ink=(255, 255, 255)) -> int:
    f = font("display2", size)
    w = int(f.getlength(text))
    d.rounded_rectangle([x, y, x + w + 28, y + int(size * 1.25)], radius=6, fill=fill)
    d.text((x + 14, y + int(size * 0.1)), text, font=f, fill=ink)
    return x + w + 28


def header(img: Image.Image, report: Report, y: int = 230):
    d = ImageDraw.Draw(img)
    wordmark(img, LEFT, y, 40)
    f = font("display2", 38)
    label = report.date_label.upper()
    d.text((RIGHT - f.getlength(label), y + 2), label, font=f, fill=MUTED)


def window_label(report: Report) -> str:
    n = report.cfg.window_days
    return "TODAY" if n == 1 else f"NEXT {n} DAYS"


# ---------------------------------------------------------------------------
# Slides (t = seconds since the slide started)


def slide_intro(img: Image.Image, report: Report, t: float):
    d = ImageDraw.Draw(img)
    e = ease(t / 0.7)
    cx = W // 2
    f = font("display", 64)
    # Centered wordmark
    total = f.getlength("DEEPLINE") + 8 + f.getlength("THROTTLE") + 16
    wordmark(img, int(cx - total / 2), int(560 - 40 * (1 - e)), 64)
    title = report.title.upper()
    ft = fit(title, "display", 230, 900)
    d.text((cx, 700 + 60 * (1 - e)), title, font=ft, fill=INK, anchor="mt")
    e2 = ease((t - 0.35) / 0.6)
    if e2 > 0:
        label = report.date.strftime("%A, %B ").upper() + str(report.date.day)
        fd = font("display2", 64)
        w = fd.getlength(label)
        d.rounded_rectangle([cx - w / 2 - 22, 960, cx + w / 2 + 22, 1050], radius=8, fill=BRAND)
        d.text((cx, 1005), label, font=fd, fill=(255, 255, 255), anchor="mm")
    e3 = ease((t - 0.7) / 0.6)
    if e3 > 0:
        names = " · ".join(a.name for a in report.areas)
        fb = font("body", 34)
        for i, line in enumerate(wrap(names, fb, 860, 4)):
            d.text((cx, 1110 + i * 50), line, font=fb, fill=MUTED + (int(255 * e3),), anchor="mt")


def _rows(img: Image.Image, report: Report, t: float, top: int, row_h: int, x_bar: int, x_end: int,
          stagger: float = 0.12, subtitle: bool = False):
    d = ImageDraw.Draw(img)
    ranked = report.ranked
    top_cm = max([a.window_high_cm or a.window_cm or 0 for a in ranked] + [10])
    fn = font("display", 58)
    fv = font("display", 58)
    fs = font("body", 26)
    for i, a in enumerate(ranked):
        e = ease((t - i * stagger) / 0.6)
        y = top + i * row_h
        if e <= 0:
            continue
        x_off = int(50 * (1 - e))
        name = a.name.upper()
        fname = fit(name, "display", 58, x_bar - LEFT - 20)
        d.text((LEFT + x_off, y), name, font=fname, fill=INK)
        if subtitle and a.spots:
            sub = ", ".join(s.name for s in a.spots)
            sub_lines = wrap(sub, fs, x_bar - LEFT - 20, 1)
            d.text((LEFT + x_off, y + 66), sub_lines[0], font=fs, fill=MUTED)
        # range (thin) and consensus (thick) bar
        span = x_end - 130 - x_bar
        lo, hi, v = a.window_low_cm or 0, a.window_high_cm or 0, (a.window_cm or 0) * e
        by = y + 20
        d.rounded_rectangle([x_bar, by + 14, x_bar + span, by + 26], radius=6, fill=PANEL)
        if hi > lo:
            d.rounded_rectangle([x_bar + span * lo / top_cm * e, by + 14, x_bar + span * hi / top_cm * e, by + 26],
                                radius=6, fill=SNOW_DIM)
        bw = max(span * v / top_cm, 8)
        d.rounded_rectangle([x_bar, by, x_bar + bw, by + 40], radius=8, fill=BRAND if i == 0 else SNOW)
        val = fmt_cm(v)
        d.text((x_end, y), val, font=fv, fill=INK, anchor="ra")
        d.text((x_end, y + 64), "cm", font=fs, fill=MUTED, anchor="ra")


def slide_leaderboard(img: Image.Image, report: Report, t: float):
    d = ImageDraw.Draw(img)
    header(img, report)
    e = ease(t / 0.5)
    d.text((LEFT, 320 - 30 * (1 - e)), "WHERE'S IT SNOWING?", font=fit("WHERE'S IT SNOWING?", "display", 112, 860), fill=INK)
    d.text((LEFT, 450), f"{window_label(report).capitalize()} at riding elevation · thin line = models' range", font=font("body", 32), fill=MUTED)
    _rows(img, report, t - 0.2, top=530, row_h=118, x_bar=420, x_end=RIGHT)


def _chart(d: ImageDraw.ImageDraw, a: AreaReport, report: Report, top: int, height: int, e: float, scale: float):
    n = len(a.days)
    colw = (RIGHT - LEFT) / n
    base = top + height
    fv = font("display", 44)
    fl = font("display2", 34)
    for i, day in enumerate(a.days):
        cx = LEFT + colw * i + colw / 2
        v = (day.snow_cm or 0)
        h = max(6, (height - 60) * min(v / scale, 1) * ease(e * 1.2 - i * 0.08))
        best = a.best_day == day.date
        col = BRAND if best else SNOW
        d.rounded_rectangle([cx - colw * 0.32, base - h, cx + colw * 0.32, base], radius=8, fill=col)
        d.text((cx, base - h - 8), fmt_cm(day.snow_cm), font=fv, fill=INK, anchor="md")
        label = "TODAY" if i == 0 else day.date.strftime("%a").upper()
        d.text((cx, base + 12), label, font=fl, fill=BRAND if best else MUTED, anchor="mt")


def slide_area(img: Image.Image, report: Report, a: AreaReport, t: float, scale: float):
    d = ImageDraw.Draw(img)
    header(img, report)
    e = ease(t / 0.5)
    name = a.name.upper()
    fname = fit(name, "display", 160, RIGHT - LEFT)
    d.text((LEFT - 60 * (1 - e), 300), name, font=fname, fill=INK)
    sub = a.spot_names if a.spot_names and a.spot_names != a.name else a.province
    d.text((LEFT, 488), wrap(sub, font("body", 32), RIGHT - LEFT, 1)[0], font=font("body", 32), fill=MUTED)

    # Big number
    d.text((LEFT, 545), window_label(report), font=font("display2", 44), fill=MUTED)
    v = (a.window_cm or 0) * ease(t / 0.9)
    fbig = font("display", 250)
    num = fmt_cm(v) if a.window_cm is not None else "–"
    d.text((LEFT - 6, 590), num, font=fbig, fill=INK)
    nx = LEFT + fbig.getlength(num) + 14
    d.text((nx, 760), "cm", font=font("display2", 100), fill=SNOW, anchor="ls")
    lo, hi = a.window_low_cm, a.window_high_cm
    rng = f"Models range {fmt_cm(lo)}–{fmt_cm(hi)} cm" if lo is not None and hi is not None else ""
    if a.agreement:
        rng += f"  ·  agreement {a.agreement}"
    d.text((LEFT, 865), rng, font=font("body", 30), fill=MUTED)

    _chart(d, a, report, top=905, height=230, e=t / 0.9, scale=scale)

    # Headline panel
    e2 = ease((t - 0.45) / 0.5)
    if e2 > 0:
        fh = font("bold", 42)
        lines = wrap(a.headline, fh, RIGHT - LEFT - 60, 3)
        ph = 40 + 56 * len(lines)
        y0 = 1210 + int(30 * (1 - e2))
        d.rounded_rectangle([LEFT, y0, RIGHT, y0 + ph], radius=18, fill=PANEL)
        d.rectangle([LEFT, y0 + 14, LEFT + 8, y0 + ph - 14], fill=BRAND)
        for i, line in enumerate(lines):
            d.text((LEFT + 36, y0 + 22 + i * 56), line, font=fh, fill=INK)
        y = y0 + ph + 22
        bits = []
        if a.best_day:
            bits.append(f"Best day: {a.best_day.strftime('%A')}")
        if a.spots:
            bits.append("By spot: " + "  ·  ".join(f"{s.name} {fmt_cm(s.window_cm)}" for s in
                                                    sorted(a.spots, key=lambda s: -(s.window_cm or 0))) + " cm")
        fb = font("body", 30)
        for b in bits:
            for line in wrap(b, fb, RIGHT - LEFT, 2):
                if y > 1490:
                    break
                d.text((LEFT, y), line, font=fb, fill=MUTED)
                y += 42
        if report.cfg.show_avalanche_ratings and a.days and any(a.days[0].avalanche):
            _avy_row(d, a, y)


def _avy_row(d: ImageDraw.ImageDraw, a: AreaReport, y: int):
    x = LEFT
    for label, rating in zip(("ALP", "TL", "BTL"), a.days[0].avalanche):
        if not rating:
            continue
        txt = f"{label} {rating.upper()}"
        col = AVY_COLORS.get(rating.lower(), MUTED)
        ink = (0, 0, 0) if rating.lower() in ("moderate", "low", "considerable") else (255, 255, 255)
        x = tag(d, x, y, txt, 26, fill=col, ink=ink) + 10


def slide_outro(img: Image.Image, report: Report, t: float):
    d = ImageDraw.Draw(img)
    e = ease(t / 0.6)
    cx = W // 2
    f = font("display", 64)
    total = f.getlength("DEEPLINE") + 8 + f.getlength("THROTTLE") + 16
    wordmark(img, int(cx - total / 2), 420, 64)
    for i, line in enumerate(["EVERY SPOT.", "EVERY MODEL."]):
        d.text((cx, 580 + i * 150 + 40 * (1 - e)), line, font=font("display", 150), fill=INK, anchor="mt")
    fd = font("display2", 60)
    label = "FULL FORECAST: LINK IN BIO"
    w = fd.getlength(label)
    d.rounded_rectangle([cx - w / 2 - 24, 920, cx + w / 2 + 24, 1010], radius=8, fill=BRAND)
    d.text((cx, 965), label, font=fd, fill=(255, 255, 255), anchor="mm")
    if report.cfg.dashboard_url:
        d.text((cx, 1050), report.cfg.dashboard_url, font=font("body", 34), fill=MUTED, anchor="mt")
    e2 = ease((t - 0.5) / 0.6)
    if e2 > 0:
        fb = font("bold", 36)
        lines = wrap("Check avalanche.ca before you ride. Carry beacon, shovel and probe.", fb, 800, 3)
        y0 = 1170
        d.rounded_rectangle([LEFT + 20, y0, RIGHT, y0 + 40 + 50 * len(lines)], radius=18, fill=PANEL)
        for i, line in enumerate(lines):
            d.text((cx - 10, y0 + 22 + i * 50), line, font=fb, fill=INK, anchor="mt")
        d.text((cx, 1360), "AI-assisted summary of public weather models", font=font("body", 28),
               fill=MUTED, anchor="mt")


# ---------------------------------------------------------------------------
# Reel


def timeline(report: Report) -> list[tuple[float, callable]]:
    scale = max([d.snow_cm or 0 for a in report.areas for d in a.days] + [10])
    seq = [(2.6, lambda img, t: slide_intro(img, report, t)),
           (4.2, lambda img, t: slide_leaderboard(img, report, t))]
    for a in report.areas:
        seq.append((2.8, lambda img, t, a=a: slide_area(img, report, a, t, scale)))
    seq.append((3.4, lambda img, t: slide_outro(img, report, t)))
    return seq


def _frame(report: Report, draw, t_slide: float, t_total: float, snow: Snowfall) -> Image.Image:
    img = backdrop().copy().convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    snow.draw(ImageDraw.Draw(layer), t_total, alpha=90)
    img.alpha_composite(layer)
    draw(img, t_slide)
    return img.convert("RGB")


def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - fall back to a system ffmpeg
        return "ffmpeg"


def render_reel(report: Report, out: Path, fps: int = FPS, audio: Path | None = None) -> Path:
    seq = timeline(report)
    duration = sum(d for d, _ in seq)
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]
    if audio and audio.exists():
        cmd += ["-stream_loop", "-1", "-i", str(audio)]
        afilter = ["-af", f"afade=t=out:st={duration - 1.5}:d=1.5"]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        afilter = []
    cmd += ["-map", "0:v", "-map", "1:a", *afilter, "-t", f"{duration:.2f}",
            "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "20",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    snow = Snowfall()
    fade = int(0.25 * fps)
    t_total, prev = 0.0, None
    try:
        for dur, draw in seq:
            n = int(round(dur * fps))
            for i in range(n):
                frame = _frame(report, draw, i / fps, t_total, snow)
                if prev is not None and i < fade:
                    frame = Image.blend(prev, frame, (i + 1) / (fade + 1))
                proc.stdin.write(frame.tobytes())
                t_total += 1 / fps
                if i == n - 1:
                    prev = frame
    finally:
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("ffmpeg failed to encode the Reel")
    return out


def reel_still(report: Report, index: int, t: float = 3.0) -> Image.Image:
    """One finished-looking frame of slide `index`, for previews and the cover image."""
    seq = timeline(report)
    _, draw = seq[index]
    return _frame(report, draw, t, 2.0, Snowfall())


# ---------------------------------------------------------------------------
# Story


def render_story(report: Report, out: Path) -> Path:
    img = backdrop().copy().convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    Snowfall(90, seed=11).draw(ImageDraw.Draw(layer), 1.3, alpha=70)
    img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(0.6)))
    d = ImageDraw.Draw(img)
    wordmark(img, LEFT, 230, 42)
    d.text((LEFT, 290), report.title.upper(), font=fit(report.title.upper(), "display", 170, 900), fill=INK)
    label = report.date.strftime("%A, %B ").upper() + str(report.date.day)
    x = tag(d, LEFT, 495, label, 40)
    d.text((x + 20, 501), window_label(report).lower().capitalize() + ", cm", font=font("body", 32), fill=MUTED)
    _rows(img, report, 10, top=595, row_h=118, x_bar=440, x_end=1010, subtitle=False)

    top = report.ranked[0]
    y0 = 595 + 118 * len(report.areas)
    line = top.social_line or top.headline
    fb = font("bold", 38)
    lines = wrap(line, fb, 860, 2)
    ph = 100 + 52 * len(lines)
    d.rounded_rectangle([LEFT, y0, 1010, y0 + ph], radius=20, fill=PANEL)
    tag(d, LEFT + 28, y0 + 24, f"MOST SNOW: {top.name.upper()}", 32)
    for i, l in enumerate(lines):
        d.text((LEFT + 30, y0 + 86 + i * 52), l, font=fb, fill=INK)
    foot = "Full forecast: link in bio"
    if report.cfg.dashboard_url:
        foot += f"  ·  {report.cfg.dashboard_url}"
    d.text((W // 2, min(y0 + ph + 30, 1750)), foot, font=fit(foot, "body", 28, 900), fill=MUTED, anchor="mt")
    img.convert("RGB").save(out, optimize=True)
    return out
