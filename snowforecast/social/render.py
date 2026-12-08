"""Draw the branded Snow Report: a vertical Reel (MP4) and a Story (PNG).

The look follows DeepLineThrottle's "Respect The Send" titles: night-blue sled
footage with falling snow, heavy condensed white titles with one glowing orange
word, wide-tracked small caps, orange rules, and navy cards with an orange edge.

Both outputs are 1080x1920. Text stays inside Instagram's safe zones (the top
~220 px and bottom ~420 px of a Reel sit under Instagram's own buttons and
caption). Frames are drawn with Pillow and piped to ffmpeg (from
imageio-ffmpeg, so no system install is needed).
"""

from __future__ import annotations

import math
import random
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..config import ROOT
from ..units import inches
from .data import AreaReport, Report

W, H = 1080, 1920
FPS = 30
FONT_DIR = ROOT / "assets" / "fonts"
LOGO = ROOT / "site" / "logo.png"
DEFAULT_BACKGROUND = ROOT / "assets" / "backgrounds" / "sled-night.jpg"

NAVY = (17, 22, 38)
CARD = (24, 31, 54, 205)
INK = (244, 246, 250)
MUTED = (143, 155, 184)        # blue-grey secondary text
ORANGE = (254, 105, 42)
SLATE = (64, 76, 106)          # range bars, empty tracks
BAR = (226, 232, 244)

AVY_COLORS = {  # Avalanche Canada danger scale colours
    "low": (82, 186, 74), "moderate": (255, 242, 0), "considerable": (247, 148, 30),
    "high": (237, 28, 36), "extreme": (35, 31, 32),
}

LEFT, RIGHT = 70, 1010
CX = W // 2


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


def _alpha(col, a: float):
    return tuple(col[:3]) + (int((col[3] if len(col) > 3 else 255) * max(0.0, min(1.0, a))),)


# ---------------------------------------------------------------------------
# Typography


def tracked_width(text: str, f: ImageFont.FreeTypeFont, spacing: float) -> float:
    return sum(f.getlength(ch) for ch in text) + spacing * max(len(text) - 1, 0)


def tracked(d: ImageDraw.ImageDraw, xy, text: str, f, fill, spacing: float = 8, anchor: str = "l") -> float:
    """Wide letter-spaced small caps. anchor: l (left), m (centre) or r (right) on x; y is the top."""
    w = tracked_width(text, f, spacing)
    x, y = xy
    x = x - w / 2 if anchor == "m" else x - w if anchor == "r" else x
    for ch in text:
        d.text((x, y), ch, font=f, fill=fill)
        x += f.getlength(ch) + spacing
    return w


def tracked_parts(d, xy, parts: list[tuple[str, tuple]], f, spacing: float = 8, anchor: str = "m"):
    """Several tracked runs of different colours on one line, e.g. white · grey · grey."""
    text = "".join(p for p, _ in parts)
    w = tracked_width(text, f, spacing)
    x, y = xy
    x = x - w / 2 if anchor == "m" else x
    for part, col in parts:
        tracked(d, (x, y), part, f, col, spacing)
        x += tracked_width(part, f, spacing) + spacing


def glow_text(img: Image.Image, xy, text: str, f, fill=ORANGE, anchor: str = "la", radius: int = 18,
              strength: float = 0.9, alpha: float = 1.0):
    """Text with a soft glow behind it, like the orange 'SEND'. Blurs only the text's own box."""
    x0, y0, x1, y1 = ImageDraw.Draw(img).textbbox(xy, text, font=f, anchor=anchor)
    pad = radius * 3
    bx, by = int(x0 - pad), int(y0 - pad)
    layer = Image.new("RGBA", (int(x1 - x0) + 2 * pad, int(y1 - y0) + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((xy[0] - bx, xy[1] - by), text, font=f, fill=_alpha(fill, strength * alpha),
                               anchor=anchor)
    glow = layer.filter(ImageFilter.GaussianBlur(radius))
    _paste(img, glow, bx, by)
    ImageDraw.Draw(img).text(xy, text, font=f, fill=_alpha(fill, alpha), anchor=anchor)


def _paste(img: Image.Image, layer: Image.Image, x: int, y: int):
    """alpha_composite that tolerates layers hanging off the edge."""
    sx, sy = max(0, -x), max(0, -y)
    w, h = min(layer.width - sx, img.width - x - sx), min(layer.height - sy, img.height - y - sy)
    if w > 0 and h > 0:
        img.alpha_composite(layer, (x + sx, y + sy), (sx, sy, sx + w, sy + h))


def title_pair(img: Image.Image, y: int, white: str, orange: str, max_size: int = 190, alpha: float = 1.0,
               width: int = 960):
    """'SNOW REPORT' with the second word orange and glowing, centred."""
    full = f"{white} {orange}".strip()
    f = fit(full, "display", max_size, width)
    x = CX - f.getlength(full) / 2
    d = ImageDraw.Draw(img)
    if white:
        d.text((x, y), white + " ", font=f, fill=_alpha(INK, alpha))
        x += f.getlength(white + " ")
    glow_text(img, (x, y), orange, f, alpha=alpha)
    return f.size


def ruled(d: ImageDraw.ImageDraw, y: int, text: str, size: int = 46, spacing: float = 16, alpha: float = 1.0,
          rule: int = 220):
    """Centred tracked text with orange rules either side, like 'LIVE 2026'."""
    f = font("display2", size)
    w = tracked(d, (CX, y), text, f, _alpha(INK, alpha), spacing, anchor="m")
    ry = y + size * 0.62
    gap = 34
    d.line([(CX - w / 2 - gap - rule, ry), (CX - w / 2 - gap, ry)], fill=_alpha(ORANGE, alpha), width=3)
    d.line([(CX + w / 2 + gap, ry), (CX + w / 2 + gap + rule, ry)], fill=_alpha(ORANGE, alpha), width=3)


def kicker(d, y: int, text: str, col=ORANGE, size: int = 34, spacing: float = 10, alpha: float = 1.0):
    tracked(d, (CX, y), text, font("display2", size), _alpha(col, alpha), spacing, anchor="m")


def card(img: Image.Image, box, alpha: float = 1.0, edge: bool = True):
    x0, y0, x1, y1 = (int(v) for v in box)
    layer = Image.new("RGBA", (x1 - x0 + 1, y1 - y0 + 1), _alpha(CARD, alpha))
    if edge:
        ImageDraw.Draw(layer).rectangle([0, 0, 6, y1 - y0], fill=_alpha(ORANGE, alpha))
    _paste(img, layer, x0, y0)


def logo(img: Image.Image, cx: int, y: int, width: int = 360, alpha: float = 1.0):
    """DeepLine Throttle mark: mountain outline over DEEPLINE / THROTTLE. site/logo.png wins if present."""
    if LOGO.exists():
        try:
            lg = Image.open(LOGO).convert("RGBA")
            lg = lg.resize((width, int(lg.height * width / lg.width)))
            if alpha < 1:
                lg.putalpha(lg.getchannel("A").point(lambda a: int(a * alpha)))
            img.alpha_composite(lg, (int(cx - width / 2), y))
            return
        except OSError:
            pass
    d = ImageDraw.Draw(img)
    s = width / 360
    pts = [(-150, 95), (-95, 40), (-75, 58), (-10, -10), (35, 40), (60, 22), (150, 95)]
    inner = [(-95, 95), (-35, 52), (-5, 75), (25, 45), (70, 95)]
    stroke = max(4, int(9 * s))
    my = y + 12 * s
    for line in (pts, inner):
        d.line([(cx + px * s, my + py * s) for px, py in line], fill=_alpha(INK, alpha), width=stroke, joint="curve")
    fd = font("bold", int(78 * s))
    d.text((cx, my + 112 * s), "DEEPLINE", font=fd, fill=_alpha(INK, alpha), anchor="mt")
    tracked(d, (cx, my + 205 * s), "THROTTLE", font("bold", int(40 * s)), _alpha(ORANGE, alpha), 12 * s, anchor="m")


# ---------------------------------------------------------------------------
# Backdrop


@lru_cache(maxsize=4)
def _photo(path: str) -> Image.Image:
    p = Path(path)
    if p.exists():
        img = Image.open(p).convert("RGB")
        # cover-crop to 9:16
        scale = max(W / img.width, H / img.height)
        img = img.resize((math.ceil(img.width * scale), math.ceil(img.height * scale)), Image.LANCZOS)
        left, top = (img.width - W) // 2, (img.height - H) // 2
        img = img.crop((left, top, left + W, top + H))
    else:
        img = Image.new("RGB", (W, H), NAVY)
    # Navy grade + darker top and bottom so text always reads.
    shade = Image.new("RGBA", (W, H))
    sd = ImageDraw.Draw(shade)
    for y in range(H):
        edge = max(0.0, 1 - min(y, H - y) / 700)
        sd.line([(0, y), (W, y)], fill=NAVY + (int(55 + 150 * edge),))
    out = img.convert("RGBA")
    out.alpha_composite(shade)
    return out


def backdrop(path: str, zoom: float = 1.0) -> Image.Image:
    return _zoomed(path, round(zoom, 3)).copy()


@lru_cache(maxsize=4)
def _zoomed(path: str, zoom: float) -> Image.Image:
    base = _photo(path)
    if zoom <= 1.0001:
        return base
    # Slow push-in (Ken Burns) around the centre; cached per 0.1% step so frames reuse it.
    a = 1 / zoom
    return base.transform((W, H), Image.AFFINE, (a, 0, (W - W * a) / 2, 0, a, (H - H * a) / 2), Image.BILINEAR)


class Snowfall:
    """Deterministic falling snow so every render of the same data is identical."""

    def __init__(self, n: int = 150, seed: int = 3):
        rng = random.Random(seed)
        self.flakes = [(rng.uniform(0, W), rng.uniform(0, H), rng.uniform(1.2, 5.5), rng.uniform(30, 120),
                        rng.uniform(0, 6.28)) for _ in range(n)]

    def draw(self, d: ImageDraw.ImageDraw, t: float, alpha: int = 170):
        for x0, y0, r, speed, ph in self.flakes:
            y = (y0 + speed * t) % (H + 20) - 10
            x = (x0 + 16 * math.sin(t * 0.7 + ph)) % W
            d.ellipse([x - r, y - r, x + r, y + r], fill=(235, 240, 250, int(alpha * (r / 5.5))))


CONF_LEVELS = {"low": 1, "medium": 2, "high": 3}


def conf_meter(d: ImageDraw.ImageDraw, x: float, y: float, level: str | None, h: int = 30, alpha: float = 1.0) -> float:
    """Three rising bars, filled orange up to the confidence level. Returns the width."""
    n = CONF_LEVELS.get((level or "").lower(), 0)
    bw, gap = max(4, h // 4), max(3, h // 7)
    for i in range(3):
        bh = h * (i + 1) / 3
        col = ORANGE if i < n else SLATE
        d.rectangle([x + i * (bw + gap), y + h - bh, x + i * (bw + gap) + bw, y + h], fill=_alpha(col, alpha))
    return 3 * bw + 2 * gap


def conf_badge(d: ImageDraw.ImageDraw, x: float, y: float, level: str | None, size: int = 28, alpha: float = 1.0,
               anchor: str = "l", label: str = " CONFIDENCE") -> float:
    """Meter plus 'HIGH CONFIDENCE'. anchor l/m on x; y is the top. Returns the width."""
    if not level:
        return 0
    f = font("display2", size)
    text = level.upper() + label
    mw = 3 * max(4, size // 4) + 2 * max(3, size // 7)
    w = mw + 12 + tracked_width(text, f, 3)
    x0 = x - w / 2 if anchor == "m" else x
    conf_meter(d, x0, y + size * 0.12, level, int(size * 0.9), alpha)
    tracked(d, (x0 + mw + 12, y), text, f, _alpha(INK, alpha), 3)
    return w


def window_label(report: Report) -> str:
    n = report.cfg.window_days
    return "TODAY" if n == 1 else f"NEXT {n} DAYS"


def date_caps(report: Report) -> str:
    return report.date.strftime("%a %b ").upper() + str(report.date.day)


def top_kicker(d, report: Report, alpha: float = 1.0):
    tracked(d, (CX, 222), "DEEPLINE THROTTLE PRESENTS", font("display2", 28), _alpha(MUTED, alpha), 9, anchor="m")


def footer(d, report: Report, y: int = 1505, alpha: float = 1.0):
    f = font("display2", 26)
    parts = [("DEEPLINE THROTTLE", _alpha(INK, alpha)),
             (f" · {date_caps(report)} {report.date.year} · LINK IN BIO", _alpha(MUTED, alpha))]
    tracked_parts(d, (CX, y), parts, f, 6)


# ---------------------------------------------------------------------------
# Slides (t = seconds since the slide started)


def slide_intro(img: Image.Image, report: Report, t: float):
    d = ImageDraw.Draw(img)
    top_kicker(d, report, ease(t / 0.5))
    e = ease((t - 0.2) / 0.6)
    if e > 0:
        kicker(d, 520, "YOUR DAILY", INK, 44, 18, alpha=e)
        title_pair(img, int(575 + 30 * (1 - e)), report.title.split()[0].upper(),
                   " ".join(report.title.split()[1:]).upper() or "", 220, alpha=e)
    e2 = ease((t - 0.5) / 0.6)
    if e2 > 0:
        ruled(d, 840, f"{date_caps(report)} {report.date.year}", 50, 16, alpha=e2)
        kicker(d, 940, f"{len(report.areas)} RIDING AREAS", alpha=e2)
    # numbered area cards, two columns, popping in one by one
    colw = (RIGHT - LEFT - 20) // 2
    for i, a in enumerate(report.areas):
        ei = ease((t - 0.8 - i * 0.09) / 0.4)
        if ei <= 0:
            continue
        col, row = i % 2, i // 2
        x0 = LEFT + col * (colw + 20)
        y0 = 1010 + row * 112
        card(img, (x0, y0, x0 + colw, y0 + 98), alpha=ei)
        d.text((x0 + 26, y0 + 8), f"{i + 1:02d}", font=font("display", 30), fill=_alpha(ORANGE, ei))
        d.text((x0 + 26, y0 + 38), a.name.upper(), font=fit(a.name.upper(), "display", 50, colw - 50),
               fill=_alpha(INK, ei))


def _rows(img: Image.Image, report: Report, t: float, top: int, row_h: int, stagger: float = 0.1):
    d = ImageDraw.Draw(img)
    ranked = report.ranked
    top_cm = max([a.window_high_cm or a.window_cm or 0 for a in ranked] + [10])
    for i, a in enumerate(ranked):
        e = ease((t - i * stagger) / 0.5)
        if e <= 0:
            continue
        y = top + i * row_h
        x_off = int(40 * (1 - e))
        card(img, (LEFT + x_off, y, RIGHT, y + row_h - 14), alpha=e)
        d.text((LEFT + 26 + x_off, y + 10), f"{i + 1:02d}", font=font("display", 30), fill=_alpha(ORANGE, e))
        conf_badge(d, LEFT + 72 + x_off, y + 12, a.confidence, 24, alpha=e, label=" CONFIDENCE")
        name = a.name.upper()
        d.text((LEFT + 26 + x_off, y + 38), name, font=fit(name, "display", 54, 300), fill=_alpha(INK, e))
        # bar: slate track, range band, consensus bar
        x_bar, span = 450, RIGHT - 185 - 450
        by = y + (row_h - 14) // 2 - 12
        d.rectangle([x_bar, by + 9, x_bar + span, by + 15], fill=_alpha(SLATE, 0.6 * e))
        lo, hi, v = a.window_low_cm or 0, a.window_high_cm or 0, (a.window_cm or 0) * e
        if hi > lo:
            d.rectangle([x_bar + span * lo / top_cm * e, by + 8, x_bar + span * hi / top_cm * e, by + 16],
                        fill=_alpha(MUTED, e))
        d.rectangle([x_bar, by, x_bar + max(span * v / top_cm, 6), by + 24], fill=_alpha(ORANGE if i == 0 else BAR, e))
        val = fmt_cm(v)
        fv = font("display", 66)
        d.text((RIGHT - 96, y + 14), val, font=fv, fill=_alpha(INK, e), anchor="ra")
        # cm on top, the same amount in inches underneath
        d.text((RIGHT - 24, y + 20), "CM", font=font("display2", 28), fill=_alpha(ORANGE, e), anchor="ra")
        d.text((RIGHT - 24, y + 52), f"{inches(v)} IN", font=font("display2", 24), fill=_alpha(MUTED, e), anchor="ra")


def slide_leaderboard(img: Image.Image, report: Report, t: float):
    d = ImageDraw.Draw(img)
    top_kicker(d, report)
    e = ease(t / 0.5)
    title_pair(img, int(262 + 20 * (1 - e)), "WHERE'S IT", "SNOWING?", 150, alpha=e)
    ruled(d, 445, window_label(report), 40, 14, alpha=e, rule=180)
    tracked(d, (CX, 506), "CM AT RIDING ELEVATION · LINE = MODELS' RANGE", font("display2", 24),
            _alpha(MUTED, e), 5, anchor="m")
    _rows(img, report, t - 0.2, top=560, row_h=112)


def _chart(img: Image.Image, a: AreaReport, top: int, height: int, e: float, scale: float):
    d = ImageDraw.Draw(img)
    card(img, (LEFT, top - 20, RIGHT, top + height + 70), edge=False)
    n = len(a.days)
    colw = (RIGHT - LEFT - 40) / n
    base = top + height
    fv = font("display", 44)
    fl = font("display2", 30)
    for i, day in enumerate(a.days):
        cx = LEFT + 20 + colw * i + colw / 2
        v = day.snow_cm or 0
        h = max(5, (height - 60) * min(v / scale, 1) * ease(e * 1.2 - i * 0.08))
        best = a.best_day == day.date
        d.rectangle([cx - colw * 0.3, base - h, cx + colw * 0.3, base], fill=ORANGE if best else BAR)
        d.text((cx, base - h - 8), fmt_cm(day.snow_cm), font=fv, fill=INK, anchor="md")
        label = "TODAY" if i == 0 else day.date.strftime("%a").upper()
        tracked(d, (cx, base + 16), label, fl, ORANGE if best else MUTED, 4, anchor="m")


def slide_area(img: Image.Image, report: Report, a: AreaReport, t: float, scale: float):
    d = ImageDraw.Draw(img)
    top_kicker(d, report)
    e = ease(t / 0.5)
    name = a.name.upper()
    fname = fit(name, "display", 170, 940)
    d.text((CX, 258 + 24 * (1 - e)), name, font=fname, fill=_alpha(INK, e), anchor="ma")
    sub = (a.spot_names if a.spot_names and a.spot_names != a.name else a.province).upper()
    fs = font("display2", 30)
    while tracked_width(sub, fs, 5) > 940 and fs.size > 20:
        fs = font("display2", fs.size - 2)
    tracked(d, (CX, 448), sub, fs, _alpha(MUTED, e), 5, anchor="m")
    ruled(d, 500, window_label(report), 40, 14, alpha=e, rule=170)

    # Big number with a glowing orange CM
    v = (a.window_cm or 0) * ease(t / 0.9)
    num = fmt_cm(v) if a.window_cm is not None else "–"
    fbig = font("display", 250)
    fcm = font("display", 120)
    total = fbig.getlength(num) + 16 + fcm.getlength("CM")
    x = CX - total / 2
    d.text((x, 545), num, font=fbig, fill=INK)
    glow_text(img, (x + fbig.getlength(num) + 16, 798), "CM", fcm, anchor="ls")
    lo, hi = a.window_low_cm, a.window_high_cm
    rng = f"{inches(a.window_cm)} IN" if a.window_cm is not None else ""
    if lo is not None and hi is not None:
        rng += f"   ·   MODELS {fmt_cm(lo)}–{fmt_cm(hi)} CM ({inches(lo)}–{inches(hi)} IN)"
    fr = font("display2", 28)
    if a.confidence:
        rng += "   ·   "
        badge_w = conf_badge(d, 0, -100, a.confidence, 32)   # measure only (drawn off-canvas)
        total = tracked_width(rng, fr, 5) + badge_w
        x0 = CX - total / 2
        tracked(d, (x0, 830), rng, fr, MUTED, 5)
        conf_badge(d, x0 + tracked_width(rng, fr, 5) + 5, 827, a.confidence, 32)
    else:
        tracked(d, (CX, 830), rng, fr, MUTED, 5, anchor="m")

    _chart(img, a, top=905, height=200, e=t / 0.9, scale=scale)

    # The AI's call
    e2 = ease((t - 0.45) / 0.5)
    if e2 > 0:
        fh = font("display2", 50)
        lines = wrap(a.headline.upper(), fh, RIGHT - LEFT - 70, 2)
        y0 = 1215 + int(24 * (1 - e2))
        ph = 66 + 54 * len(lines)
        card(img, (LEFT, y0, RIGHT, y0 + ph), alpha=e2)
        tracked(d, (LEFT + 34, y0 + 14), "THE CALL", font("display2", 26), _alpha(ORANGE, e2), 8)
        for i, line in enumerate(lines):
            d.text((LEFT + 34, y0 + 48 + i * 54), line, font=fh, fill=_alpha(INK, e2))
        y = y0 + ph + 18
        bits = []
        if a.best_day:
            bits.append(("BEST DAY ", a.best_day.strftime("%A").upper()))
        if a.spots:
            bits.append(("BY SPOT ", "  ·  ".join(f"{s.name.upper()} {fmt_cm(s.window_cm)} CM" for s in
                                                    sorted(a.spots, key=lambda s: -(s.window_cm or 0)))))
        fb = font("display2", 30)
        for k, val in bits:
            if y > 1462:
                break
            while tracked_width(k + val, fb, 4) > RIGHT - LEFT and fb.size > 20:
                fb = font("display2", fb.size - 2)
            tracked_parts(d, (LEFT, y), [(k, _alpha(ORANGE, e2)), (val, _alpha(INK, e2))], fb, 4, anchor="l")
            y += 42
        if report.cfg.show_avalanche_ratings and a.days and any(a.days[0].avalanche):
            _avy_row(d, a, y + 4)


def _avy_row(d: ImageDraw.ImageDraw, a: AreaReport, y: int):
    x = LEFT
    f = font("display2", 26)
    for label, rating in zip(("ALP", "TL", "BTL"), a.days[0].avalanche):
        if not rating:
            continue
        txt = f"{label} {rating.upper()}"
        col = AVY_COLORS.get(rating.lower(), MUTED)
        ink = (0, 0, 0) if rating.lower() in ("moderate", "low", "considerable") else (255, 255, 255)
        w = f.getlength(txt)
        d.rectangle([x, y, x + w + 24, y + 36], fill=col)
        d.text((x + 12, y + 3), txt, font=f, fill=ink)
        x += w + 34


def slide_outro(img: Image.Image, report: Report, t: float):
    d = ImageDraw.Draw(img)
    e = ease(t / 0.6)
    logo(img, CX, int(300 + 20 * (1 - e)), 340, alpha=e)
    title_pair(img, 640, "EVERY SPOT.", "EVERY MODEL.", 120, alpha=e)
    ruled(d, 800, "FULL FORECAST", 44, 14, alpha=e, rule=170)
    kicker(d, 870, "LINK IN BIO", alpha=e, size=40, spacing=12)
    if report.cfg.dashboard_url:
        tracked(d, (CX, 930), report.cfg.dashboard_url.upper(), font("display2", 26), _alpha(MUTED, e), 4, anchor="m")
    e2 = ease((t - 0.5) / 0.6)
    if e2 > 0:
        y0 = 1020
        card(img, (LEFT, y0, RIGHT, y0 + 190), alpha=e2)
        tracked(d, (LEFT + 34, y0 + 18), "BEFORE YOU RIDE", font("display2", 26), _alpha(ORANGE, e2), 8)
        fh = font("display2", 46)
        for i, line in enumerate(wrap("CHECK AVALANCHE.CA. CARRY BEACON, SHOVEL AND PROBE.", fh, RIGHT - LEFT - 70, 2)):
            d.text((LEFT + 34, y0 + 56 + i * 52), line, font=fh, fill=_alpha(INK, e2))
        tracked(d, (CX, 1250), "AI-ASSISTED SUMMARY OF PUBLIC WEATHER MODELS", font("display2", 24),
                _alpha(MUTED, e2), 5, anchor="m")


# ---------------------------------------------------------------------------
# Reel


def timeline(report: Report) -> list[tuple[float, callable]]:
    scale = max([d.snow_cm or 0 for a in report.areas for d in a.days] + [10])
    seq = [(3.4, lambda img, t: slide_intro(img, report, t)),
           (4.2, lambda img, t: slide_leaderboard(img, report, t))]
    for a in report.areas:
        seq.append((3.0, lambda img, t, a=a: slide_area(img, report, a, t, scale)))
    seq.append((3.4, lambda img, t: slide_outro(img, report, t)))
    return seq


def _background_path(report: Report) -> str:
    bg = getattr(report.cfg, "background", "") or ""
    return str(ROOT / bg) if bg else str(DEFAULT_BACKGROUND)


def _frame(report: Report, draw, t_slide: float, t_total: float, snow: Snowfall, duration: float,
           with_footer: bool = True) -> Image.Image:
    img = backdrop(_background_path(report), 1.0 + 0.08 * t_total / max(duration, 1))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    snow.draw(ImageDraw.Draw(layer), t_total)
    img.alpha_composite(layer)
    draw(img, t_slide)
    if with_footer:
        footer(ImageDraw.Draw(img), report)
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
    fade = int(0.3 * fps)
    t_total, prev = 0.0, None
    try:
        for k, (dur, draw) in enumerate(seq):
            n = int(round(dur * fps))
            for i in range(n):
                frame = _frame(report, draw, i / fps, t_total, snow, duration, with_footer=0 < k < len(seq) - 1)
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
    return _frame(report, draw, t, 2.0, Snowfall(), 30.0, with_footer=0 < index < len(seq) - 1)


# ---------------------------------------------------------------------------
# Story


def render_story(report: Report, out: Path) -> Path:
    """The daily Story: the ranking, one short line, and a big call to the website.

    Stories posted through the API can't carry a link sticker, so the address is
    printed large and the copy points to the link in bio.
    """
    img = backdrop(_background_path(report), 1.0)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    Snowfall(110, seed=11).draw(ImageDraw.Draw(layer), 1.3, alpha=150)
    img.alpha_composite(layer)
    d = ImageDraw.Draw(img)
    top_kicker(d, report)
    words = report.title.upper().split()
    title_pair(img, 258, words[0], " ".join(words[1:]), 160)
    ruled(d, 440, f"{date_caps(report)} {report.date.year}", 42, 14, rule=170)
    kicker(d, 500, f"{window_label(report)} · CM / INCHES AT RIDING ELEVATION", size=26, spacing=6)
    row_h = 100
    _rows(img, report, 10, top=548, row_h=row_h)

    # One short line about the area with the most snow
    top = report.ranked[0]
    y0 = 548 + row_h * len(report.areas) + 4
    line = (top.social_line or top.headline).upper()
    fh = font("display2", 40)
    lines = wrap(line, fh, RIGHT - LEFT - 70, 2)
    ph = 62 + 44 * len(lines)
    card(img, (LEFT, y0, RIGHT, y0 + ph))
    tracked_parts(d, (LEFT + 34, y0 + 14), [("MOST SNOW ", ORANGE), (top.name.upper(), INK)],
                  font("display2", 26), 8, anchor="l")
    for i, l in enumerate(lines):
        d.text((LEFT + 34, y0 + 48 + i * 44), l, font=fh, fill=INK)

    # Call to action: the website, printed big
    y = y0 + ph + 26
    kicker(d, y, "FULL FORECAST FOR EVERY SPOT", INK, 30, 10)
    url = (report.cfg.dashboard_url or "").upper()
    if url:
        fu = fit(url, "display", 92, 940)
        glow_text(img, (CX, y + 40), url, fu, anchor="mt", radius=14)
        y += 40 + fu.size
    tracked_parts(d, (CX, y + 12), [("FREE PUBLIC VIEW", INK), (" · SIGN UP FOR MORE · ", MUTED), ("LINK IN BIO", ORANGE)],
                  font("display2", 28), 6)
    img.convert("RGB").save(out, optimize=True)
    return out
