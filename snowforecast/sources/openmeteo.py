"""Open-Meteo multi-model forecasts (HRDPS, RDPS, GDPS, ECMWF, GFS, ICON, UKMO).

Free API for non-commercial use. For commercial use set OPEN_METEO_API_KEY;
the collector then calls the customer endpoint instead.
"""

from __future__ import annotations

import os
from collections import defaultdict
from datetime import date

from .. import http
from ..config import Area, Config
from ..store import Value, log_run, upsert_values
from ..timeutil import local_today

SOURCE = "open-meteo"
FREE_URL = "https://api.open-meteo.com/v1/forecast"
CUSTOMER_URL = "https://customer-api.open-meteo.com/v1/forecast"

DAILY = {
    "snowfall_sum": ("snowfall_cm", "cm"),
    "precipitation_sum": ("precip_mm", "mm"),
    "temperature_2m_max": ("temp_max_c", "C"),
    "temperature_2m_min": ("temp_min_c", "C"),
    "wind_speed_10m_max": ("wind_max_kmh", "km/h"),
    "wind_gusts_10m_max": ("gust_max_kmh", "km/h"),
}
HOURLY = ["freezing_level_height"]
PAST_DAYS = 3
FORECAST_DAYS = 16


def fetch(area: Area, models: list[str]) -> dict:
    key = os.environ.get("OPEN_METEO_API_KEY", "").strip()
    params = {
        "latitude": area.lat,
        "longitude": area.lon,
        "elevation": area.elevation_m,
        "models": ",".join(models),
        "daily": ",".join(DAILY),
        "hourly": ",".join(HOURLY),
        "timezone": area.timezone,
        "past_days": PAST_DAYS,
        "forecast_days": FORECAST_DAYS,
    }
    url = FREE_URL
    if key:
        url = CUSTOMER_URL
        params["apikey"] = key
    return http.get_json(url, params=params)


def _split_key(key: str, base: str, models: list[str]) -> str | None:
    """'snowfall_sum_gem_global' -> 'gem_global'. A bare key means a single model."""
    if key == base:
        return models[0] if len(models) == 1 else None
    prefix = base + "_"
    if key.startswith(prefix) and key[len(prefix):] in models:
        return key[len(prefix):]
    return None


def parse(area: Area, payload: dict, models: list[str], today: date) -> list[Value]:
    out: list[Value] = []
    daily = payload.get("daily", {})
    days = [date.fromisoformat(d) for d in daily.get("time", [])]
    for key, series in daily.items():
        if key == "time":
            continue
        for base, (variable, unit) in DAILY.items():
            model = _split_key(key, base, models)
            if model is None:
                continue
            for d, v in zip(days, series):
                if v is None:
                    continue
                kind = "forecast" if d >= today else "estimate"
                out.append(Value(area.id, d, SOURCE, model, variable, v, unit, kind))

    hourly = payload.get("hourly", {})
    times = hourly.get("time", [])
    for key, series in hourly.items():
        model = _split_key(key, "freezing_level_height", models)
        if model is None:
            continue
        by_day: dict[date, list[float]] = defaultdict(list)
        for t, v in zip(times, series):
            if v is not None:
                by_day[date.fromisoformat(t[:10])].append(v)
        for d, vals in by_day.items():
            kind = "forecast" if d >= today else "estimate"
            out.append(Value(area.id, d, SOURCE, model, "freezing_level_min_m", min(vals), "m", kind))
            out.append(Value(area.id, d, SOURCE, model, "freezing_level_max_m", max(vals), "m", kind))
    return out


def collect(conn, cfg: Config) -> int:
    models = list(cfg.models)
    total = 0
    for area in cfg.areas.values():
        today = local_today(area.timezone)
        try:
            values = parse(area, fetch(area, models), models, today)
            n = upsert_values(conn, values, today)
            log_run(conn, SOURCE, area.id, "ok", n)
            total += n
        except Exception as exc:  # keep going for other areas
            log_run(conn, SOURCE, area.id, "error", 0, repr(exc))
            print(f"[{SOURCE}] {area.id}: {exc!r}")
    return total
