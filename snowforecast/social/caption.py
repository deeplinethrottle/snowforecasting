"""The Instagram caption that goes with every Reel: a full written snow report.

Instagram allows 2,200 characters and 5 hashtags. The caption gives every
area its total, the models' range, the AI's call, the best day, temperatures,
freezing level (m and ft) and per-spot totals. When that is too long it drops
detail in steps (temps, then freezing level, then spots, then best day, then
trims the calls) so it always fits.
"""

from __future__ import annotations

from .data import AreaReport, Report
from ..units import inches
from .render import fmt_cm

MAX_CAPTION = 2200
BUDGET = 2150          # margin: Instagram counts some emoji as two characters
MAX_HASHTAGS = 5

# Detail levels, most to least. Each later level drops one more item.
LEVELS = [
    dict(temps=True, freezing=True, spots=True, best=True, call=999),
    dict(temps=False, freezing=True, spots=True, best=True, call=999),
    dict(temps=False, freezing=False, spots=True, best=True, call=999),
    dict(temps=False, freezing=False, spots=False, best=True, call=999),
    dict(temps=False, freezing=False, spots=False, best=False, call=999),
    dict(temps=False, freezing=False, spots=False, best=False, call=70),
    dict(temps=False, freezing=False, spots=False, best=False, call=0),
]
M_TO_FT = 3.28084


def caption_marker(report: Report) -> str:
    """First line of the caption; also used to spot a report that is already posted."""
    return f"DeepLineThrottle {report.title} · {report.date_label}"


def _trim(text: str, n: int) -> str:
    if len(text) <= n:
        return text
    cut = text[: n - 1].rsplit(" ", 1)[0].rstrip(",.;:")
    return cut + "…"


def _temps(a: AreaReport, n: int) -> str:
    days = a.days[:n]
    hi = [d.temp_max_c for d in days if d.temp_max_c is not None]
    lo = [d.temp_min_c for d in days if d.temp_min_c is not None]
    if not hi or not lo:
        return ""
    return f"{round(min(lo))} to {round(max(hi))}°C"


def _freezing(a: AreaReport, n: int) -> str:
    """Freezing level over the window: 'Freezing level 1,150 m (3,800 ft)' or a low–high range."""
    vals = [d.freezing_m for d in a.days[:n] if d.freezing_m is not None]
    if not vals:
        return ""
    lo, hi = round(min(vals) / 50) * 50, round(max(vals) / 50) * 50
    flo, fhi = round(lo * M_TO_FT / 100) * 100, round(hi * M_TO_FT / 100) * 100
    if hi - lo < 100:
        mid = round((min(vals) + max(vals)) / 2 / 50) * 50
        return f"Freezing level {mid:,} m ({round(mid * M_TO_FT / 100) * 100:,} ft)"
    return f"Freezing level {lo:,}–{hi:,} m ({flo:,}–{fhi:,} ft)"


def _area_block(a: AreaReport, rank: int, report: Report, lvl: dict) -> list[str]:
    rng = ""
    if a.window_low_cm is not None and a.window_high_cm is not None and a.window_high_cm > a.window_low_cm:
        rng = (f" (models {fmt_cm(a.window_low_cm)}–{fmt_cm(a.window_high_cm)} cm,"
               f" {inches(a.window_low_cm)}–{inches(a.window_high_cm)} in)")
    lead = "🔥 " if rank == 0 and (a.window_cm or 0) >= 1 else ""
    out = [f"{lead}{a.name.upper()}: {fmt_cm(a.window_cm)} cm ({inches(a.window_cm)} in){rng}"]
    if lvl["call"] and a.headline:
        out.append(_trim(a.headline, lvl["call"]).rstrip(".") + ".")
    facts = []
    if lvl["best"] and a.best_day:
        facts.append(f"Best day: {a.best_day.strftime('%a')}")
    if lvl["temps"]:
        t = _temps(a, report.cfg.window_days)
        if t:
            facts.append(t)
    if facts:
        out.append(" · ".join(facts))
    if lvl["freezing"]:
        fz = _freezing(a, report.cfg.window_days)
        if fz:
            out.append(fz)
    if lvl["spots"] and a.spots:
        out.append("Spots: " + " · ".join(f"{s.name} {fmt_cm(s.window_cm)} cm ({inches(s.window_cm)} in)" for s in
                                           sorted(a.spots, key=lambda s: -(s.window_cm or 0))))
    return out


def _compose(report: Report, lvl: dict, with_social: bool) -> str:
    cfg = report.cfg
    n = cfg.window_days
    lines = [f"❄️ {caption_marker(report)}"]
    if cfg.safety:
        lines += [f"⚠️ {cfg.safety}", ""]
    lines.append(f"Snow in the next {n} days at riding elevation, best to worst:" if n > 1
                 else "Snow today at riding elevation, best to worst:")
    top = report.ranked[0]
    if with_social and top.caption_line:
        lines += ["", top.caption_line]
    for i, a in enumerate(report.ranked):
        lines.append("")
        lines += _area_block(a, i, report, lvl)
    lines += ["", f"📍 Full forecast for every spot: link in bio"]
    if cfg.footer:
        lines += ["", cfg.footer]
    tags = [t.lstrip("#") for t in cfg.hashtags][:MAX_HASHTAGS]
    if tags:
        lines += ["", " ".join(f"#{t}" for t in tags)]
    return "\n".join(lines)


def build_caption(report: Report, budget: int = BUDGET) -> str:
    text = ""
    for with_social in (True, False):
        for lvl in LEVELS:
            text = _compose(report, lvl, with_social)
            if len(text) <= budget:
                return text
    return text[:MAX_CAPTION]
