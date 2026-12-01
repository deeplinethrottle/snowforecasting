"""Long-range monthly outlooks: above / near / below normal precipitation and temperature.

Ensemble: Open-Meteo seasonal API (ECMWF SEAS5 members), daily totals per member.
Normal:   30 years of ERA5 reanalysis for the same point (Open-Meteo archive API),
          cached once per area in the climate_normals table.

For each calendar month, the share of members in the upper / lower third of the
30-year record gives probabilities of above / below normal, like the official
ECCC and NOAA outlooks. Beyond ~16 days the dashboard shows this instead of cm.
"""

from __future__ import annotations

import calendar
import os
import statistics
from collections import defaultdict
from datetime import date

from .. import http
from ..config import Area, Config
from ..store import log_run, now_utc
from ..timeutil import local_today

SOURCE = "seasonal-ecmwf"
SEASONAL_URL = ("https://seasonal-api.open-meteo.com/v1/seasonal", "https://customer-seasonal-api.open-meteo.com/v1/seasonal")
ARCHIVE_URL = ("https://archive-api.open-meteo.com/v1/archive", "https://customer-archive-api.open-meteo.com/v1/archive")
CLIMATE_YEARS = (1996, 2025)
VARIABLES = {"precipitation_sum": ("precip", "sum"), "temperature_2m_max": ("temp", "mean")}
MIN_COVERAGE = 0.5   # need at least half of a month inside the ensemble to rate it
EQUAL_CHANCES = 40.0  # no category reaches this probability -> "none" (near equal chances)

NORMALS = """
CREATE TABLE IF NOT EXISTS climate_normals (
    area_id  TEXT NOT NULL,
    month    INTEGER NOT NULL,
    variable TEXT NOT NULL,   -- precip (monthly total, mm) | temp (mean daily max, C)
    lower    REAL NOT NULL,   -- 33rd percentile
    upper    REAL NOT NULL,   -- 67th percentile
    mean     REAL NOT NULL,
    years    INTEGER NOT NULL,
    PRIMARY KEY (area_id, month, variable)
);
"""


def _url(pair: tuple[str, str]) -> tuple[str, dict]:
    key = os.environ.get("OPEN_METEO_API_KEY", "").strip()
    return (pair[1], {"apikey": key}) if key else (pair[0], {})


def terciles(values: list[float]) -> tuple[float, float]:
    q = statistics.quantiles(values, n=3, method="inclusive")
    return q[0], q[1]


def aggregate(days: list[date], series: list[float | None], how: str) -> dict[tuple[int, int], tuple[float, int]]:
    """{(year, month): (value, days counted)}"""
    buckets: dict[tuple[int, int], list[float]] = defaultdict(list)
    for d, v in zip(days, series):
        if v is not None:
            buckets[(d.year, d.month)].append(v)
    out = {}
    for ym, vals in buckets.items():
        out[ym] = (sum(vals) if how == "sum" else sum(vals) / len(vals), len(vals))
    return out


def build_normals(conn, area: Area) -> None:
    url, extra = _url(ARCHIVE_URL)
    payload = http.get_json(url, params={
        "latitude": area.lat, "longitude": area.lon,
        "start_date": f"{CLIMATE_YEARS[0]}-01-01", "end_date": f"{CLIMATE_YEARS[1]}-12-31",
        "daily": ",".join(VARIABLES), "timezone": area.timezone, **extra,
    })
    daily = payload["daily"]
    days = [date.fromisoformat(t) for t in daily["time"]]
    for om_var, (var, how) in VARIABLES.items():
        per_month: dict[int, list[float]] = defaultdict(list)
        for (y, m), (v, n) in aggregate(days, daily[om_var], how).items():
            if n >= calendar.monthrange(y, m)[1] - 1:
                per_month[m].append(v)
        for m, vals in per_month.items():
            lo, hi = terciles(vals)
            conn.execute("INSERT OR REPLACE INTO climate_normals VALUES (?,?,?,?,?,?,?)",
                         (area.id, m, var, lo, hi, sum(vals) / len(vals), len(vals)))


def categorize(member_values: list[float], lower: float, upper: float) -> tuple[str, float, dict]:
    n = len(member_values)
    probs = {
        "below": 100.0 * sum(v < lower for v in member_values) / n,
        "above": 100.0 * sum(v > upper for v in member_values) / n,
    }
    probs["near"] = 100.0 - probs["below"] - probs["above"]
    cat, p = max(probs.items(), key=lambda kv: kv[1])
    if p < EQUAL_CHANCES:
        return "none", round(p, 1), probs
    return cat, round(p, 1), probs


def outlook_for_area(conn, area: Area, today: date) -> int:
    if not conn.execute("SELECT 1 FROM climate_normals WHERE area_id = ? LIMIT 1", (area.id,)).fetchone():
        build_normals(conn, area)
    normals = {(r["month"], r["variable"]): r for r in
               conn.execute("SELECT * FROM climate_normals WHERE area_id = ?", (area.id,))}

    url, extra = _url(SEASONAL_URL)
    payload = http.get_json(url, params={
        "latitude": area.lat, "longitude": area.lon, "daily": ",".join(VARIABLES),
        "timezone": area.timezone, **extra,
    })
    daily = payload["daily"]
    days = [date.fromisoformat(t) for t in daily["time"]]
    fetched = now_utc()
    rows = 0
    for om_var, (var, how) in VARIABLES.items():
        members = [k for k in daily if k == om_var or k.startswith(om_var + "_member")]
        per_month: dict[tuple[int, int], list[float]] = defaultdict(list)
        for key in members:
            for (y, m), (v, n) in aggregate(days, daily[key], how).items():
                month_days = calendar.monthrange(y, m)[1]
                if date(y, m, month_days) < today or n < MIN_COVERAGE * month_days:
                    continue
                # Scale partial-month totals to a full month so they compare with normals.
                per_month[(y, m)].append(v * month_days / n if how == "sum" else v)
        for (y, m), vals in sorted(per_month.items()):
            normal = normals.get((m, var))
            if not normal or len(vals) < 5:
                continue
            cat, p, _ = categorize(vals, normal["lower"], normal["upper"])
            anomaly = statistics.median(vals) - normal["mean"]
            start = date(y, m, 1)
            end = date(y, m, calendar.monthrange(y, m)[1])
            conn.execute(
                """INSERT OR REPLACE INTO outlooks
                   (area_id, period_start, period_end, source, variable, category, probability, anomaly,
                    issued_date, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (area.id, start.isoformat(), end.isoformat(), SOURCE, var, cat, p, round(anomaly, 1),
                 today.isoformat(), fetched),
            )
            rows += 1
    return rows


def collect(conn, cfg: Config) -> int:
    conn.executescript(NORMALS)
    total = 0
    for area in cfg.areas.values():
        try:
            n = outlook_for_area(conn, area, local_today(area.timezone))
            log_run(conn, SOURCE, area.id, "ok" if n else "skipped", n)
            total += n
        except Exception as exc:
            log_run(conn, SOURCE, area.id, "error", 0, repr(exc))
            print(f"[{SOURCE}] {area.id}: {exc!r}")
    return total
