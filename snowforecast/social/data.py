"""Read the forecast exports into what one Snow Report needs.

Inputs (all written by the collector and the AI layer):

    <exports>/areas/<id>.json   daily snow, temperature and wind per area and spot
    <exports>/ai/<id>.json      the AI outlook (optional: the report works without it)
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from ..config import ROOT
from ..timeutil import local_today
from ..units import add_inches

SOCIAL_CONFIG = Path(os.environ.get("SOCIAL_CONFIG", ROOT / "config" / "social.toml"))

# Words that would quote an avalanche rating; text containing them is not used
# on screen while ratings are switched off.
_AVY_WORDS = re.compile(r"avalanche|considerable|danger|high hazard|extreme", re.I)
# Emoji and pictographs: the brand fonts cannot draw them on images.
_EMOJI = re.compile("[\U0001F000-\U0001FFFF☀-➿️‍]")


@dataclass
class SocialConfig:
    title: str = "Snow Report"
    timezone: str = "America/Edmonton"
    areas: list[str] = field(default_factory=list)
    window_days: int = 3
    chart_days: int = 5
    dashboard_url: str = ""
    show_avalanche_ratings: bool = False
    audio: str = ""
    background: str = ""
    instagram_username: str = "deeplinethrottle"
    instagram_post: str = "story"       # story | reel | both
    hashtags: list[str] = field(default_factory=list)
    footer: str = ""
    safety: str = ""


def load_social_config(path: Path | str = SOCIAL_CONFIG) -> SocialConfig:
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    r, c = raw.get("report", {}), raw.get("caption", {})
    cfg = SocialConfig(
        title=r.get("title", "Snow Report"),
        timezone=r.get("timezone", "America/Edmonton"),
        areas=list(r.get("areas", [])),
        window_days=int(r.get("window_days", 3)),
        chart_days=int(r.get("chart_days", 5)),
        dashboard_url=r.get("dashboard_url", ""),
        show_avalanche_ratings=bool(r.get("show_avalanche_ratings", False)),
        audio=r.get("audio", ""),
        background=r.get("background", ""),
        instagram_username=raw.get("instagram", {}).get("username", "deeplinethrottle"),
        instagram_post=raw.get("instagram", {}).get("post", "story"),
        hashtags=list(c.get("hashtags", [])),
        footer=c.get("footer", ""),
        safety=c.get("safety", ""),
    )
    # Environment override, so a workflow variable can flip it without a commit.
    env = os.environ.get("SOCIAL_SHOW_AVALANCHE", "").strip().lower()
    if env in ("true", "1", "yes"):
        cfg.show_avalanche_ratings = True
    elif env in ("false", "0", "no"):
        cfg.show_avalanche_ratings = False
    return cfg


@dataclass
class Day:
    date: date
    snow_cm: float | None
    low_cm: float | None
    high_cm: float | None
    temp_max_c: float | None
    temp_min_c: float | None
    gust_kmh: float | None
    freezing_m: float | None = None     # blended daily low of the freezing level
    avalanche: tuple[str | None, str | None, str | None] = (None, None, None)


@dataclass
class Spot:
    id: str
    name: str
    window_cm: float | None


@dataclass
class AreaReport:
    id: str
    name: str
    spot_names: str
    province: str
    today: date
    days: list[Day]                     # chart_days days from today
    window_cm: float | None             # total over window_days
    window_low_cm: float | None
    window_high_cm: float | None
    agreement: str | None               # high | medium | low (AI or blend)
    confidence: str | None              # overall: the AI's rating, else model agreement
    headline: str                       # safe for the media
    social_line: str                    # the AI's social line, safe for the media (no emoji)
    caption_line: str                   # the same line with its emoji, for the caption
    best_day: date | None
    spots: list[Spot] = field(default_factory=list)


@dataclass
class Report:
    date: date
    title: str
    generated_at: str
    areas: list[AreaReport]
    cfg: SocialConfig
    has_ai: bool

    @property
    def ranked(self) -> list[AreaReport]:
        return sorted(self.areas, key=lambda a: -(a.window_cm or 0))

    @property
    def date_label(self) -> str:
        return self.date.strftime("%a %b ") + str(self.date.day)


def clean_text(text: str | None, allow_avalanche: bool, keep_emoji: bool = False) -> str:
    """Strip emoji (images only); drop the text entirely if it talks about avalanche danger while that is off."""
    if not text:
        return ""
    if not allow_avalanche and _AVY_WORDS.search(text):
        return ""
    if not keep_emoji:
        text = _EMOJI.sub("", text)
    return add_inches(re.sub(r"\s{2,}", " ", text).strip())


def _sum(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals), 1) if vals else None


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _window(daily: list[dict], today: date, n: int) -> list[dict]:
    want = {(today + timedelta(days=i)).isoformat() for i in range(n)}
    return [r for r in daily if r["valid_date"] in want]


def _fallback_headline(days: list[Day], window_cm: float | None, window_days: int) -> str:
    snowy = [d for d in days if (d.snow_cm or 0) >= 5]
    if not snowy:
        return "Mostly dry: a few cm at most" if (window_cm or 0) >= 1 else "Dry stretch ahead"
    biggest = max(snowy, key=lambda d: d.snow_cm or 0)
    return add_inches(f"Most snow {biggest.date.strftime('%A')}: about {round(biggest.snow_cm)} cm")


def build_area(exports: Path, area_id: str, cfg: SocialConfig) -> AreaReport | None:
    doc = _read(exports / "areas" / f"{area_id}.json")
    if not doc:
        return None
    today = date.fromisoformat(doc["today"])
    rows = _window(doc.get("daily", []), today, max(cfg.chart_days, cfg.window_days))
    by_date = {r["valid_date"]: r for r in rows}
    days = []
    for i in range(cfg.chart_days):
        d = today + timedelta(days=i)
        r = by_date.get(d.isoformat(), {})
        days.append(Day(
            date=d, snow_cm=r.get("snow_cm"), low_cm=r.get("snow_low_cm"), high_cm=r.get("snow_high_cm"),
            temp_max_c=r.get("temp_max_c"), temp_min_c=r.get("temp_min_c"), gust_kmh=r.get("gust_max_kmh"),
            freezing_m=r.get("freezing_level_m"),
            avalanche=(r.get("avy_alpine"), r.get("avy_treeline"), r.get("avy_below_treeline")),
        ))
    win = _window(doc.get("daily", []), today, cfg.window_days)
    window_cm = _sum(r.get("snow_cm") for r in win)
    low = _sum(r.get("snow_low_cm") if r.get("snow_low_cm") is not None else r.get("snow_cm") for r in win)
    high = _sum(r.get("snow_high_cm") if r.get("snow_high_cm") is not None else r.get("snow_cm") for r in win)
    confs = [r.get("confidence") for r in win if r.get("confidence")]
    agreement = min(confs, key=["low", "medium", "high"].index) if confs else None

    ai = _read(exports / "ai" / f"{area_id}.json") or {}
    allow = cfg.show_avalanche_ratings
    headline = clean_text(ai.get("headline"), allow) or _fallback_headline(days, window_cm, cfg.window_days)
    social = clean_text(ai.get("social_caption"), allow)
    caption_line = clean_text(ai.get("social_caption"), allow, keep_emoji=True)
    agreement = (ai.get("model_agreement") or {}).get("level") or agreement
    confidence = ai.get("confidence") if ai.get("confidence") in ("high", "medium", "low") else agreement
    best = None
    for b in ai.get("best_days") or []:
        try:
            best = date.fromisoformat(b["date"])
            break
        except (KeyError, ValueError):
            continue

    spots = []
    for sid in doc.get("spots") or []:
        sdoc = _read(exports / "areas" / f"{sid}.json")
        if sdoc:
            stoday = date.fromisoformat(sdoc["today"])
            spots.append(Spot(sid, sdoc["name"],
                              _sum(r.get("snow_cm") for r in _window(sdoc.get("daily", []), stoday, cfg.window_days))))

    return AreaReport(
        id=area_id, name=doc["name"], spot_names=doc.get("spot", ""), province=doc.get("province", ""),
        today=today, days=days, window_cm=window_cm, window_low_cm=low, window_high_cm=high,
        agreement=agreement, confidence=confidence, headline=headline, social_line=social, caption_line=caption_line, best_day=best, spots=spots,
    )


def build_report(exports: Path | str, cfg: SocialConfig | None = None, on: date | None = None) -> Report:
    exports = Path(exports)
    cfg = cfg or load_social_config()
    summary = _read(exports / "summary.json") or {}
    ids = cfg.areas or [a["id"] for a in summary.get("areas", []) if not a.get("parent")]
    areas = [a for a in (build_area(exports, i, cfg) for i in ids) if a]
    if not areas:
        raise SystemExit(f"No area exports found in {exports}")
    return Report(
        date=on or local_today(cfg.timezone),
        title=cfg.title,
        generated_at=summary.get("generated_at") or datetime.now().isoformat(),
        areas=areas,
        cfg=cfg,
        has_ai=(exports / "ai" / "summary.json").exists(),
    )
