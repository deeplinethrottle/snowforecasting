"""US National Weather Service gridded forecast (Hyder, Alaska only).

No key needed. NWS asks for a descriptive User-Agent; set SNOW_USER_AGENT to
add contact details if you want them to be able to reach you.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .. import http
from ..config import Config
from ..store import Value, log_run, upsert_values
from ..timeutil import local_today

SOURCE = "nws"
HEADERS = {"Accept": "application/geo+json"}

# grid field -> (variable, unit, aggregation)
FIELDS = {
    "snowfallAmount": ("snowfall_cm", "cm", "sum"),
    "quantitativePrecipitation": ("precip_mm", "mm", "sum"),
    "maxTemperature": ("temp_max_c", "C", "max"),
    "minTemperature": ("temp_min_c", "C", "min"),
    "windSpeed": ("wind_max_kmh", "km/h", "max"),
    "windGust": ("gust_max_kmh", "km/h", "max"),
}

_DUR = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?$")


def parse_duration(text: str) -> timedelta:
    m = _DUR.match(text)
    if not m:
        raise ValueError(f"bad duration {text!r}")
    d, h, mi = (int(x) if x else 0 for x in m.groups())
    return timedelta(days=d, hours=h, minutes=mi)


def _convert(value: float, uom: str, unit: str) -> float:
    uom = uom.split(":")[-1]
    if unit == "cm" and uom == "mm":
        return value / 10.0
    if unit == "mm" and uom == "cm":
        return value * 10.0
    if unit == "km/h" and uom == "m_s-1":
        return value * 3.6
    if unit == "C" and uom == "degF":
        return (value - 32) / 1.8
    return value


def parse_grid(area_id: str, grid: dict, tz: str, today: date) -> list[Value]:
    props = grid.get("properties", grid)
    zone = ZoneInfo(tz)
    out: list[Value] = []
    for field, (variable, unit, agg) in FIELDS.items():
        layer = props.get(field) or {}
        uom = layer.get("uom", "")
        per_day: dict[date, list[float]] = defaultdict(list)
        for item in layer.get("values", []):
            if item.get("value") is None:
                continue
            start_s, dur_s = item["validTime"].split("/")
            start = datetime.fromisoformat(start_s)
            dur = parse_duration(dur_s)
            value = _convert(float(item["value"]), uom, unit)
            if agg == "sum":
                # Spread accumulations over the local days they cover, hour by hour.
                hours = max(int(dur.total_seconds() // 3600), 1)
                for i in range(hours):
                    d = (start + timedelta(hours=i)).astimezone(zone).date()
                    per_day[d].append(value / hours)
            else:
                per_day[start.astimezone(zone).date()].append(value)
        for d, vals in per_day.items():
            if d < today - timedelta(days=1):
                continue
            v = sum(vals) if agg == "sum" else (max(vals) if agg == "max" else min(vals))
            out.append(Value(area_id, d, SOURCE, "nws-grid", variable, v, unit,
                             "forecast" if d >= today else "estimate"))
    return out


def collect(conn, cfg: Config) -> int:
    total = 0
    for area in cfg.areas.values():
        if not area.nws_point:
            continue
        today = local_today(area.timezone)
        try:
            lat, lon = area.nws_point
            point = http.get_json(f"https://api.weather.gov/points/{lat:.4f},{lon:.4f}", headers=HEADERS)
            grid = http.get_json(point["properties"]["forecastGridData"], headers=HEADERS)
            values = parse_grid(area.id, grid, area.timezone, today)
            n = upsert_values(conn, values, today)
            log_run(conn, SOURCE, area.id, "ok", n)
            total += n
        except Exception as exc:
            log_run(conn, SOURCE, area.id, "error", 0, repr(exc))
            print(f"[{SOURCE}] {area.id}: {exc!r}")
    return total
