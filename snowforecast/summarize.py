"""Blend all sources into one row per area and day (table area_daily).

Past days use observations first (snow pillow depth change, then ECCC
precipitation analysis when it was cold enough), then model estimates.
Future days use a weighted blend of the models still inside their useful
range, with the spread between models turned into a confidence label.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date, timedelta

from .config import Config, children
from .store import now_utc
from .timeutil import local_today

AREA_DAILY = """
CREATE TABLE IF NOT EXISTS area_daily (
    area_id        TEXT NOT NULL,
    valid_date     TEXT NOT NULL,
    basis          TEXT NOT NULL,   -- observed | estimate | forecast
    snow_cm        REAL,
    snow_low_cm    REAL,
    snow_high_cm   REAL,
    snow_source    TEXT,
    models_used    INTEGER,
    confidence     TEXT,            -- high | medium | low (forecast days)
    temp_max_c     REAL,
    temp_min_c     REAL,
    wind_max_kmh   REAL,
    gust_max_kmh   REAL,
    freezing_level_m REAL,
    snow_depth_cm  REAL,
    avy_alpine     TEXT,
    avy_treeline   TEXT,
    avy_below_treeline TEXT,
    updated_at     TEXT NOT NULL,
    PRIMARY KEY (area_id, valid_date)
);
"""

NWS_WEIGHT = 2.0
COLD_ENOUGH_C = 1.0      # daily max at riding elevation; below this precipitation fell as snow
SNOW_RATIO_CM_PER_MM = 1.0  # 10:1 snow-to-water ratio


def latest_values(conn, area_id: str, start: date, end: date) -> dict:
    """{(valid_date, source, model, variable): value} using the newest issue of each."""
    rows = conn.execute(
        """SELECT valid_date, source, model, variable, value FROM daily_values v
           WHERE area_id = ? AND valid_date BETWEEN ? AND ?
             AND issued_date = (SELECT MAX(issued_date) FROM daily_values w
                                WHERE w.area_id = v.area_id AND w.valid_date = v.valid_date
                                  AND w.source = v.source AND w.model = v.model AND w.variable = v.variable)""",
        (area_id, start.isoformat(), end.isoformat()),
    ).fetchall()
    return {(r["valid_date"], r["source"], r["model"], r["variable"]): r["value"] for r in rows}


def weighted_mean(pairs: list[tuple[float, float]]) -> float | None:
    total_w = sum(w for _, w in pairs)
    if not pairs or total_w == 0:
        return None
    return sum(v * w for v, w in pairs) / total_w


def confidence(values: list[float]) -> str:
    if len(values) < 2:
        return "low"
    spread = max(values) - min(values)
    mid = statistics.median(values)
    if spread <= max(3.0, 0.4 * mid):
        return "high"
    if spread <= max(8.0, 0.9 * mid):
        return "medium"
    return "low"


def model_blend(vals: dict, day: str, variable: str, cfg: Config, lead: int) -> tuple[float | None, list[float]]:
    pairs, raw = [], []
    for (d, source, model, var), v in vals.items():
        if d != day or var != variable or v is None:
            continue
        if source == "open-meteo":
            m = cfg.models.get(model.split("@")[0])
            if not m or lead > m.max_days:
                continue
            pairs.append((v, m.weight))
        elif source == "nws":
            pairs.append((v, NWS_WEIGHT))
        else:
            continue
        raw.append(v)
    return weighted_mean(pairs), raw


def summarize_area(conn, cfg: Config, area_id: str, today: date, past_days: int = 45, future_days: int = 16) -> int:
    start, end = today - timedelta(days=past_days), today + timedelta(days=future_days)
    vals = latest_values(conn, area_id, start, end)
    spots = children(cfg, area_id)
    if spots:
        # Pool every spot's models instead of the area's own point: one model run
        # per spot, tagged model@spot so they stay separate in the blend.
        vals = {k: v for k, v in vals.items() if k[1] not in ("open-meteo", "nws")}
        for spot in spots:
            for (d, source, model, var), v in latest_values(conn, spot.id, start, end).items():
                if source in ("open-meteo", "nws"):
                    vals[(d, source, f"{model}@{spot.id}", var)] = v
    avy = {
        r["valid_date"]: r
        for r in conn.execute("SELECT * FROM avalanche WHERE area_id = ? AND valid_date BETWEEN ? AND ?",
                              (area_id, start.isoformat(), end.isoformat()))
    }
    by_day_source = defaultdict(dict)
    for (d, source, model, var), v in vals.items():
        by_day_source[d][(source, model, var)] = v

    updated = now_utc()
    count = 0
    day = start
    while day <= end:
        ds = day.isoformat()
        lead = (day - today).days
        snow, snow_raw = model_blend(vals, ds, "snowfall_cm", cfg, max(lead, 0))
        tmax, _ = model_blend(vals, ds, "temp_max_c", cfg, max(lead, 0))
        tmin, _ = model_blend(vals, ds, "temp_min_c", cfg, max(lead, 0))
        wind, _ = model_blend(vals, ds, "wind_max_kmh", cfg, max(lead, 0))
        gust, _ = model_blend(vals, ds, "gust_max_kmh", cfg, max(lead, 0))
        fz, _ = model_blend(vals, ds, "freezing_level_min_m", cfg, max(lead, 0))
        here = by_day_source.get(ds, {})
        depth = next((v for (s, _, var), v in here.items() if s == "bc-pillow" and var == "snow_depth_cm"), None)

        if lead >= 0:
            basis, source = "forecast", "models"
            low = min(snow_raw) if snow_raw else None
            high = max(snow_raw) if snow_raw else None
            conf = confidence(snow_raw) if snow_raw else None
        else:
            basis, conf, low, high, source = "estimate", None, None, None, "models"
            pillow = next((v for (s, _, var), v in here.items()
                           if s == "bc-pillow" and var == "snow_depth_change_cm"), None)
            precip = next((v for (s, _, var), v in here.items()
                           if s == "eccc-rdpa" and var == "precip_obs_mm"), None)
            if pillow is not None:
                basis, source, snow = "observed", "snow pillow", max(pillow, 0.0)
            elif precip is not None and tmax is not None and tmax <= COLD_ENOUGH_C:
                basis, source, snow = "observed", "ECCC precip analysis", precip * SNOW_RATIO_CM_PER_MM
            elif precip is not None and tmax is not None:
                basis, source, snow = "observed", "ECCC precip analysis (rain)", 0.0

        if snow is None and tmax is None and depth is None and ds not in avy:
            day += timedelta(days=1)
            continue

        a = avy.get(ds)
        conn.execute(
            """INSERT OR REPLACE INTO area_daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (area_id, ds, basis, _r(snow), _r(low), _r(high), source, len(snow_raw), conf,
             _r(tmax), _r(tmin), _r(wind), _r(gust), _r(fz, 0), _r(depth),
             a["alpine"] if a else None, a["treeline"] if a else None, a["below_treeline"] if a else None,
             updated),
        )
        count += 1
        day += timedelta(days=1)
    return count


def _r(v, nd=1):
    return None if v is None else round(v, nd)


def summarize(conn, cfg: Config) -> int:
    conn.executescript(AREA_DAILY)
    total = 0
    for area in cfg.areas.values():
        total += summarize_area(conn, cfg, area.id, local_today(area.timezone))
    return total
