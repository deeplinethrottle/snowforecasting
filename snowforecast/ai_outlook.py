"""AI forecast layer: Claude compares the weather models per riding area and
writes a short, plain-language outlook for sledders.

For each area the code first builds a "brief": every model's snowfall for the
next 10 days, how far apart the models are, freezing levels against riding
elevation, wind, recent observed snow, avalanche danger and the monthly
outlook. Claude reads the brief, weighs where the models agree and disagree,
and returns a fixed JSON shape (see OUTLOOK_SCHEMA).

Results are kept in the ai_outlooks table (one row per generation, so history
is kept) and exported to:

    data/exports/ai/summary.json     every area's latest outlook
    data/exports/ai/<area>.json      one area's latest outlook

An area is only regenerated when its brief changed and the last outlook is at
least AI_MIN_HOURS old (default 6), or when the local day rolled over. That
keeps the API bill to a few calls per area per day.

Run: python -m snowforecast.ai_outlook [--force] [--area revelstoke ...]
Needs ANTHROPIC_API_KEY. Without it the step prints a notice and exits 0.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .config import Area, Config, children, load_config
from .export import EXPORT_DIR
from .store import connect, now_utc
from .summarize import AREA_DAILY, confidence, latest_values
from .timeutil import local_today

MODEL = os.environ.get("AI_MODEL", "").strip() or "claude-opus-5-5"
EFFORT = os.environ.get("AI_EFFORT", "").strip() or "medium"
MIN_HOURS = float(os.environ.get("AI_MIN_HOURS", "").strip() or 6)
FORECAST_DAYS = 10
PROMPT_VERSION = "3"

AI_TABLE = """
CREATE TABLE IF NOT EXISTS ai_outlooks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    area_id       TEXT NOT NULL,
    local_date    TEXT NOT NULL,   -- the area's "today" when written
    generated_at  TEXT NOT NULL,
    model         TEXT NOT NULL,   -- Claude model that actually answered
    brief_hash    TEXT NOT NULL,
    outlook_json  TEXT NOT NULL,
    input_tokens  INTEGER,
    output_tokens INTEGER
);
CREATE INDEX IF NOT EXISTS idx_ai_area ON ai_outlooks (area_id, id);
"""

SYSTEM = """You are the forecaster for DeepLineThrottle, a snowmobile (sled) brand riding the backcountry of British Columbia, Alberta and Hyder, Alaska. You write the outlook riders read before deciding where and when to ride.

You get a brief for one riding area: each weather model's daily snowfall at the riding elevation, the blended consensus with a low-high range, the spread between models, temperatures, freezing levels, wind, recent observed snow, avalanche danger and a monthly outlook.

How to weigh the models:
- Short-range Canadian high-resolution models (HRDPS, then RDPS) are the most trustworthy for days 0-2 in BC terrain. ECMWF is the best guide from about day 3 onward. GFS, ICON, UKMO and GDPS add a vote.
- Agreement matters more than any single model. When most models land close together, say so plainly and be confident. When one model is an outlier, name it and say whether it is the bullish or bearish case. When they are spread widely, say the timing or amount is uncertain and give the range, not a single number.
- Beyond about day 7 treat totals as a trend, not a number.
- A freezing level near or above the riding elevation means rain or heavy wet snow at the riding spot; call that out. Strong wind (gusts over about 60 km/h) means wind-loading, poor visibility and scoured alpine.
- "Observed" days are measured (snow pillow or precipitation analysis); prefer them over model estimates for the past.

How to write:
- Plain language a rider understands on a phone. Short sentences. Centimetres and Celsius. Name days by weekday (e.g. "Thursday night"), using the dates given.
- Sled-focused: fresh snow, when it lands, base, visibility, wind, rain risk, and the best days to go.
- Be honest. Never hype snow the models do not show. If it is a dry spell, say so.
- Mention avalanche danger when it is Considerable or higher. Whenever you mention avalanches, point riders to the sources in the brief's avalanche_advice, worded the same way; do not name other avalanche websites. When the brief has no avalanche ratings, say there is no rating rather than guessing one. Never invent a rating that is not in the brief.
- The social caption is for an Instagram Reel or Story: one or two punchy lines, at most one or two emoji, no hashtags, and do not quote avalanche danger ratings in it.
- When the brief lists riding_spots, the area's numbers pool all of them. Compare the spots: where the most snow falls, differences in freezing level, wind or avalanche danger, and which spot to pick on which day. Give one or two sentences per spot in "spots", in the order listed. When there are no riding_spots, return an empty "spots" list.
- Use only facts from the brief. Do not add information about places, events or conditions that the brief does not contain."""

OUTLOOK_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string", "description": "At most about 70 characters, e.g. 'Big dump Thursday night, bluebird Saturday'."},
        "outlook": {"type": "string", "description": "2-4 sentences: what is coming over the next week for riders."},
        "next_storm": {
            "type": "object",
            "properties": {
                "expected": {"type": "boolean"},
                "start_date": {"type": "string", "description": "YYYY-MM-DD, or empty when none expected."},
                "end_date": {"type": "string", "description": "YYYY-MM-DD, or empty when none expected."},
                "snow_low_cm": {"type": "number"},
                "snow_high_cm": {"type": "number"},
                "summary": {"type": "string"},
            },
            "required": ["expected", "start_date", "end_date", "snow_low_cm", "snow_high_cm", "summary"],
            "additionalProperties": False,
        },
        "best_days": {
            "type": "array",
            "description": "Up to 3 best riding days in the next 7, best first.",
            "items": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "why": {"type": "string"},
                },
                "required": ["date", "why"],
                "additionalProperties": False,
            },
        },
        "model_agreement": {
            "type": "object",
            "properties": {
                "level": {"type": "string", "enum": ["high", "medium", "low"]},
                "summary": {"type": "string", "description": "One or two sentences on where models agree and which ones disagree."},
                "outliers": {"type": "array", "items": {"type": "string"}, "description": "Model labels that disagree with the rest."},
            },
            "required": ["level", "summary", "outliers"],
            "additionalProperties": False,
        },
        "concerns": {
            "type": "array",
            "description": "Short warnings: rain or high freezing level, wind, avalanche danger, thin base. Empty when none.",
            "items": {"type": "string"},
        },
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "social_caption": {"type": "string"},
        "spots": {
            "type": "array",
            "description": "One entry per riding spot in the brief's riding_spots, in order; empty when there are none.",
            "items": {
                "type": "object",
                "properties": {
                    "spot_id": {"type": "string"},
                    "summary": {"type": "string", "description": "1-2 sentences comparing this spot with the others."},
                },
                "required": ["spot_id", "summary"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["headline", "outlook", "next_storm", "best_days", "model_agreement", "concerns", "confidence", "social_caption", "spots"],
    "additionalProperties": False,
}


# ---------------------------------------------------------------------------
# Brief


def _r(v, nd=1):
    return None if v is None else round(v, nd)


def build_brief(conn, cfg: Config, area: Area, today: date) -> dict:
    """Everything Claude needs for one area, as compact JSON-ready data."""
    end = today + timedelta(days=FORECAST_DAYS - 1)
    labels = {m.id: m.label for m in cfg.models.values()}
    spots = children(cfg, area.id)

    # An area with riding spots uses each model's average across its spots, the
    # same models the area's blend pools.
    sources = [spot.id for spot in spots] or [area.id]
    pooled: dict[tuple, list[float]] = defaultdict(list)
    for src in sources:
        for k, v in latest_values(conn, src, today, end).items():
            if v is not None:
                pooled[k].append(v)
    vals = {k: sum(v) / len(v) for k, v in pooled.items()}

    per_model: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(dict))
    for (d, source, model, var), v in vals.items():
        if v is None:
            continue
        if source == "open-meteo":
            m = cfg.models.get(model)
            if not m or (date.fromisoformat(d) - today).days > m.max_days:
                continue
            name = labels.get(model, model)
        elif source == "nws":
            name = "US NWS"
        else:
            continue
        per_model[d][name][var] = v

    daily = {
        r["valid_date"]: dict(r)
        for r in conn.execute(
            "SELECT * FROM area_daily WHERE area_id = ? AND valid_date BETWEEN ? AND ? ORDER BY valid_date",
            (area.id, (today - timedelta(days=3)).isoformat(), end.isoformat()),
        )
    }

    days = []
    for i in range(FORECAST_DAYS):
        d = (today + timedelta(days=i)).isoformat()
        models = per_model.get(d, {})
        snow = {name: _r(x.get("snowfall_cm")) for name, x in sorted(models.items()) if x.get("snowfall_cm") is not None}
        blend = daily.get(d, {})
        if not snow and not blend:
            continue
        values = list(snow.values())
        fz = [x["freezing_level_max_m"] for x in models.values() if x.get("freezing_level_max_m") is not None]
        days.append({
            "date": d,
            "weekday": date.fromisoformat(d).strftime("%A"),
            "lead_days": i,
            "snow_cm_by_model": snow,
            "models_reporting": len(values),
            "snow_median_cm": _r(statistics.median(values)) if values else None,
            "snow_spread_cm": _r(max(values) - min(values)) if values else None,
            "agreement": confidence(values) if values else None,
            "consensus_snow_cm": blend.get("snow_cm"),
            "consensus_range_cm": [blend.get("snow_low_cm"), blend.get("snow_high_cm")],
            "temp_max_c": blend.get("temp_max_c"),
            "temp_min_c": blend.get("temp_min_c"),
            "freezing_level_lowest_m": blend.get("freezing_level_m"),
            "freezing_level_highest_m_any_model": _r(max(fz), 0) if fz else None,
            "wind_max_kmh": blend.get("wind_max_kmh"),
            "gust_max_kmh": blend.get("gust_max_kmh"),
        })

    recent = [
        {"date": d, "snow_cm": r["snow_cm"], "basis": r["basis"], "source": r["snow_source"],
         "snow_depth_cm": r["snow_depth_cm"]}
        for d, r in sorted(daily.items()) if d < today.isoformat()
    ]
    depth = next((r["snow_depth_cm"] for _, r in sorted(daily.items(), reverse=True) if r["snow_depth_cm"] is not None), None)
    avy = [
        {"date": r["valid_date"], "alpine": r["alpine"], "treeline": r["treeline"], "below_treeline": r["below_treeline"]}
        for r in conn.execute(
            "SELECT valid_date, alpine, treeline, below_treeline FROM avalanche "
            "WHERE area_id = ? AND valid_date >= ? ORDER BY valid_date LIMIT 3",
            (area.id, today.isoformat()),
        )
    ]
    outlooks = [
        {k: r[k] for k in ("period_start", "period_end", "variable", "category", "probability", "anomaly")}
        for r in conn.execute(
            "SELECT * FROM outlooks WHERE area_id = ? AND period_end >= ? ORDER BY period_start LIMIT 6",
            (area.id, today.isoformat()),
        )
    ]
    return {
        "area": {"id": area.id, "name": area.name, "riding_spot": area.spot, "province_or_state": area.province,
                 "riding_elevation_m": area.elevation_m},
        "today": today.isoformat(),
        "today_weekday": today.strftime("%A"),
        "forecast_days": days,
        "recent_days": recent,
        "latest_snow_depth_cm": depth,
        "avalanche_danger": avy,
        "avalanche_advice": area.avalanche_advice,
        "monthly_outlook": outlooks,
        "riding_spots": [spot_brief(conn, spot, today, end) for spot in spots],
    }


def spot_brief(conn, spot: Area, today: date, end: date) -> dict:
    """One riding spot's own blended days, for comparing spots inside an area."""
    rows = conn.execute(
        "SELECT * FROM area_daily WHERE area_id = ? AND valid_date BETWEEN ? AND ? ORDER BY valid_date",
        (spot.id, today.isoformat(), end.isoformat()),
    ).fetchall()
    avy = conn.execute(
        "SELECT alpine, treeline, below_treeline FROM avalanche WHERE area_id = ? AND valid_date >= ? "
        "ORDER BY valid_date LIMIT 1", (spot.id, today.isoformat()),
    ).fetchone()
    return {
        "spot_id": spot.id,
        "name": spot.name,
        "riding_elevation_m": spot.elevation_m,
        "days": [
            {"date": r["valid_date"], "snow_cm": r["snow_cm"], "range_cm": [r["snow_low_cm"], r["snow_high_cm"]],
             "agreement": r["confidence"], "freezing_level_lowest_m": r["freezing_level_m"],
             "gust_max_kmh": r["gust_max_kmh"]}
            for r in rows
        ],
        "avalanche_danger_next": dict(avy) if avy else None,
    }


def brief_hash(brief: dict) -> str:
    raw = json.dumps({"v": PROMPT_VERSION, "model": MODEL, "brief": brief}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Claude call


class OutlookError(RuntimeError):
    pass


def ask_claude(client, brief: dict) -> tuple[dict, str, object]:
    """Returns (outlook, model_that_answered, usage)."""
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": OUTLOOK_SCHEMA}},
        # If a safety classifier ever declines, the API retries on Anthropic's recommended fallback model.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{
            "role": "user",
            "content": "Write the outlook for this riding area.\n\n<brief>\n"
                       + json.dumps(brief, separators=(",", ":"))
                       + "\n</brief>",
        }],
    )
    if response.stop_reason == "refusal":
        raise OutlookError("model declined the request")
    if response.stop_reason == "max_tokens":
        raise OutlookError("response hit max_tokens")
    text = next((b.text for b in response.content if b.type == "text"), None)
    if not text:
        raise OutlookError(f"no text in response (stop_reason={response.stop_reason})")
    try:
        return json.loads(text), response.model, response.usage
    except json.JSONDecodeError as exc:
        raise OutlookError(f"invalid JSON from model: {exc}") from exc


# ---------------------------------------------------------------------------
# Store and export


def latest_row(conn, area_id: str):
    return conn.execute(
        "SELECT * FROM ai_outlooks WHERE area_id = ? ORDER BY id DESC LIMIT 1", (area_id,)
    ).fetchone()


def needs_refresh(prev, h: str, today: date, now: datetime, force: bool = False) -> bool:
    if force or prev is None:
        return True
    if prev["local_date"] != today.isoformat():
        return True
    if prev["brief_hash"] == h:
        return False
    age = now - datetime.fromisoformat(prev["generated_at"])
    return age >= timedelta(hours=MIN_HOURS)


def export_outlooks(conn, cfg: Config, out_dir: Path = EXPORT_DIR / "ai") -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {"generated_at": now_utc(), "disclaimer": DISCLAIMER, "areas": []}
    for area in cfg.areas.values():
        # A riding spot shows its area's outlook; spot_summary is the line about this spot.
        row = latest_row(conn, area.parent or area.id)
        if row is None:
            continue
        outlook = json.loads(row["outlook_json"])
        doc = {
            "id": area.id,
            "name": area.name,
            "spot": area.spot,
            "outlook_for": area.parent or area.id,
            "local_date": row["local_date"],
            "generated_at": row["generated_at"],
            "ai_model": row["model"],
            "avalanche_advice": area.avalanche_advice,
            **outlook,
        }
        if area.parent:
            doc["spot_summary"] = next((x["summary"] for x in outlook.get("spots", []) if x["spot_id"] == area.id), None)
        summary["areas"].append(doc)
        (out_dir / f"{area.id}.json").write_text(json.dumps({**doc, "disclaimer": DISCLAIMER}, indent=1))
    path = out_dir / "summary.json"
    path.write_text(json.dumps(summary, indent=1))
    return path


DISCLAIMER = ("AI-written summary of public weather model forecasts. Conditions change fast in the mountains: "
              "read the avalanche_advice for each area before riding.")


def run(conn, cfg: Config, client, areas: list[str] | None = None, force: bool = False,
        now: datetime | None = None) -> dict:
    conn.executescript(AREA_DAILY + AI_TABLE)
    now = now or datetime.now(timezone.utc)
    result = {"written": [], "skipped": [], "failed": []}
    for area in cfg.areas.values():
        if areas and area.id not in areas:
            continue
        if area.parent:
            # Spots are compared inside their area's outlook instead of getting their own.
            continue
        today = local_today(area.timezone, now)
        brief = build_brief(conn, cfg, area, today)
        if not brief["forecast_days"]:
            result["failed"].append(f"{area.id}: no forecast data")
            continue
        h = brief_hash(brief)
        if not needs_refresh(latest_row(conn, area.id), h, today, now, force):
            result["skipped"].append(area.id)
            continue
        try:
            outlook, model, usage = ask_claude(client, brief)
        except Exception as exc:  # one area failing must not stop the rest
            result["failed"].append(f"{area.id}: {exc!r}"[:300])
            continue
        conn.execute(
            "INSERT INTO ai_outlooks (area_id, local_date, generated_at, model, brief_hash, outlook_json, "
            "input_tokens, output_tokens) VALUES (?,?,?,?,?,?,?,?)",
            (area.id, today.isoformat(), now.replace(microsecond=0).isoformat(), model, h,
             json.dumps(outlook), getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None)),
        )
        conn.commit()
        result["written"].append(f"{area.id} ({getattr(usage, 'input_tokens', '?')} in / "
                                 f"{getattr(usage, 'output_tokens', '?')} out tokens)")
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="snowforecast.ai_outlook")
    p.add_argument("--force", action="store_true", help="regenerate even if nothing changed")
    p.add_argument("--area", nargs="*", help="limit to these area ids")
    p.add_argument("--brief", metavar="AREA", help="print the brief for one area and exit (no API call)")
    args = p.parse_args(argv)
    cfg = load_config()
    conn = connect()
    conn.executescript(AREA_DAILY + AI_TABLE)
    if args.brief:
        area = cfg.areas[args.brief]
        print(json.dumps(build_brief(conn, cfg, area, local_today(area.timezone)), indent=1))
        return 0
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        print("ai-outlook: ANTHROPIC_API_KEY not set, skipping AI outlooks")
        print(f"ai-outlook export: {export_outlooks(conn, cfg)}")
        return 0
    import anthropic

    client = anthropic.Anthropic()
    result = run(conn, cfg, client, args.area, args.force)
    for key in ("written", "skipped", "failed"):
        print(f"ai-outlook {key}: {', '.join(result[key]) or '-'}")
    print(f"ai-outlook export: {export_outlooks(conn, cfg)}")
    conn.close()
    # Fail only if every attempted area failed, so the data branch still gets published otherwise.
    return 1 if result["failed"] and not result["written"] and not result["skipped"] else 0


if __name__ == "__main__":
    sys.exit(main())
