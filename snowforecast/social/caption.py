"""The Instagram caption that goes with the Reel."""

from __future__ import annotations

from .data import Report
from .render import fmt_cm

MAX_CAPTION = 2200
MAX_HASHTAGS = 30


def caption_marker(report: Report) -> str:
    """First line of the caption; also used to spot a report that is already posted."""
    return f"DeepLineThrottle {report.title} · {report.date_label}"


def build_caption(report: Report) -> str:
    cfg = report.cfg
    n = cfg.window_days
    lines = [f"❄️ {caption_marker(report)}", ""]
    lines.append(f"Snow in the next {n} days at riding elevation (models' range):" if n > 1
                 else "Snow today at riding elevation (models' range):")
    for a in report.ranked:
        rng = ""
        if a.window_low_cm is not None and a.window_high_cm is not None and a.window_high_cm > a.window_low_cm:
            rng = f" ({fmt_cm(a.window_low_cm)}–{fmt_cm(a.window_high_cm)})"
        lines.append(f"• {a.name}: {fmt_cm(a.window_cm)} cm{rng}")
    top = report.ranked[0]
    if top.caption_line:
        lines += ["", f"{top.name}: {top.caption_line}"]
    lines += ["", "Full forecast for every spot: link in bio"]
    if cfg.footer:
        lines += ["", cfg.footer]
    tags = [t.lstrip("#") for t in cfg.hashtags][:MAX_HASHTAGS]
    if tags:
        lines += ["", " ".join(f"#{t}" for t in tags)]
    text = "\n".join(lines)
    return text[:MAX_CAPTION]
