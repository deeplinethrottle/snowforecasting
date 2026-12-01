"""Write JSON files for the dashboard and the Reels/Stories generator.

data/exports/summary.json      every area: today, quick-pick totals, avalanche, outlooks
data/exports/areas/<id>.json   one area: daily rows for the last 45 and next 16 days
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .config import Config, children
from .ranges import LABELS, all_picks
from .store import DB_PATH, now_utc
from .timeutil import local_today

EXPORT_DIR = DB_PATH.parent / "exports"


def _rows(conn, sql, *args):
    return [dict(r) for r in conn.execute(sql, args)]


def range_summary(daily: list[dict], outlooks: list[dict], start: date, end: date) -> dict:
    total_days = (end - start).days + 1
    in_range = [r for r in daily if start.isoformat() <= r["valid_date"] <= end.isoformat()]
    with_snow = [r for r in in_range if r["snow_cm"] is not None]
    out = {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": total_days,
        "days_with_data": len(with_snow),
        "snow_cm": round(sum(r["snow_cm"] for r in with_snow), 1) if with_snow else None,
        "snow_low_cm": None,
        "snow_high_cm": None,
        "basis": sorted({r["basis"] for r in with_snow}),
    }
    lows = [r["snow_low_cm"] if r["snow_low_cm"] is not None else r["snow_cm"] for r in with_snow]
    highs = [r["snow_high_cm"] if r["snow_high_cm"] is not None else r["snow_cm"] for r in with_snow]
    if with_snow:
        out["snow_low_cm"] = round(sum(lows), 1)
        out["snow_high_cm"] = round(sum(highs), 1)
    if len(with_snow) < total_days:
        # Beyond the model horizon: give the long-range outlook instead of centimetres.
        out["outlooks"] = [
            o for o in outlooks
            if o["period_start"] <= end.isoformat() and o["period_end"] >= start.isoformat()
        ]
    return out


def export(conn, cfg: Config, out_dir: Path = EXPORT_DIR) -> Path:
    (out_dir / "areas").mkdir(parents=True, exist_ok=True)
    summary = {"generated_at": now_utc(), "quick_picks": LABELS, "areas": []}
    for area in cfg.areas.values():
        today = local_today(area.timezone)
        daily = _rows(conn, "SELECT * FROM area_daily WHERE area_id = ? ORDER BY valid_date", area.id)
        for r in daily:
            r.pop("area_id", None)
        outlooks = _rows(
            conn,
            "SELECT period_start, period_end, source, variable, category, probability, anomaly, issued_date "
            "FROM outlooks WHERE area_id = ? AND period_end >= ? ORDER BY period_start",
            area.id, today.isoformat(),
        )
        avy = _rows(conn, "SELECT valid_date, region, alpine, treeline, below_treeline, url, issued_at "
                          "FROM avalanche WHERE area_id = ? AND valid_date >= ? ORDER BY valid_date",
                    area.id, today.isoformat())
        stations = _rows(conn, "SELECT source, station_id, name, lat, lon, elevation_m, distance_km FROM stations "
                               "WHERE area_id = ?", area.id)
        meta = {
            "id": area.id, "name": area.name, "spot": area.spot, "province": area.province,
            "lat": area.lat, "lon": area.lon, "elevation_m": area.elevation_m,
            "timezone": area.timezone, "today": today.isoformat(),
            # parent: the area this riding spot belongs to; spots: the area's riding spots
            "parent": area.parent, "spots": [c.id for c in children(cfg, area.id)],
        }
        picks = {name: range_summary(daily, outlooks, s, e) for name, (s, e) in all_picks(today).items()}
        today_row = next((r for r in daily if r["valid_date"] == today.isoformat()), None)
        summary["areas"].append({**meta, "today_conditions": today_row, "quick_picks": picks,
                                 "avalanche": avy, "outlooks": outlooks, "stations": stations})
        (out_dir / "areas" / f"{area.id}.json").write_text(
            json.dumps({**meta, "generated_at": summary["generated_at"], "daily": daily,
                        "avalanche": avy, "outlooks": outlooks, "stations": stations}, indent=1)
        )
    path = out_dir / "summary.json"
    path.write_text(json.dumps(summary, indent=1))
    return path
