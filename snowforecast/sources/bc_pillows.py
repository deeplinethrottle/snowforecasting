"""BC Automated Snow Weather Stations (snow pillows): observed snow depth and SWE.

Hourly CSVs from the BC River Forecast Centre, matched to each riding area by
the nearest station (station list from the DataBC open map service). A station
can be pinned per area with `pillow_station = "2A06P"` in config/areas.toml.
"""

from __future__ import annotations

import csv
import io
import math
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .. import http
from ..config import Config
from ..store import Value, log_run, upsert_values
from ..timeutil import local_today

SOURCE = "bc-pillow"
DATA_URL = "https://www.env.gov.bc.ca/wsd/data_searches/snow/asws/data/{code}.csv"
STATIONS_WFS = "https://openmaps.gov.bc.ca/geo/pub/wfs"
STATIONS_LAYER = "pub:WHSE_WATER_MANAGEMENT.SSL_SNOW_ASWS_STNS_SP"
SERIES = {"SD": ("snow_depth_cm", "cm"), "SW": ("swe_mm", "mm")}
MAX_DISTANCE_KM = 35  # farther pillows sit in a different snow climate; fall back to ECCC
KEEP_DAYS = 10


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def fetch_stations() -> list[dict]:
    payload = http.get_json(STATIONS_WFS, params={
        "service": "WFS", "version": "2.0.0", "request": "GetFeature",
        "typeName": STATIONS_LAYER, "outputFormat": "json", "srsName": "EPSG:4326",
    })
    stations = []
    for f in payload.get("features", []):
        p = {k.upper(): v for k, v in (f.get("properties") or {}).items()}
        geom = f.get("geometry") or {}
        coords = geom.get("coordinates") or [None, None]
        code = p.get("LOCATION_ID") or p.get("STATION_ID") or p.get("SNOW_ASWS_STN_ID")
        if not code or coords[0] is None:
            continue
        stations.append({
            "code": str(code).strip(),
            "name": p.get("LOCATION_NAME") or p.get("STATION_NAME") or "",
            "lat": float(coords[1]),
            "lon": float(coords[0]),
            "elevation_m": p.get("ELEVATION"),
            "status": (p.get("STATUS") or "").lower(),
        })
    return stations


def pick_station(area, stations: list[dict], available: set[str]) -> dict | None:
    best, best_score = None, float("inf")
    for s in stations:
        if s["code"] not in available:
            continue
        dist = haversine_km(area.lat, area.lon, s["lat"], s["lon"])
        if dist > MAX_DISTANCE_KM:
            continue
        dz = abs(float(s["elevation_m"]) - area.elevation_m) if s["elevation_m"] else 500
        score = dist + dz / 50.0  # 50 m of elevation difference ~ 1 km of distance
        if score < best_score:
            best, best_score = dict(s, distance_km=round(dist, 1)), score
    return best


def parse_csv(text: str) -> tuple[list[str], dict[str, list[tuple[datetime, float]]]]:
    """Return (column codes, {code: [(utc time, value), ...]})."""
    reader = csv.reader(io.StringIO(text))
    header = next(reader)
    codes = [h.strip().split(" ")[0] for h in header[1:]]
    series: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    for row in reader:
        if not row or not row[0].strip():
            continue
        try:
            ts = datetime.fromisoformat(row[0].strip().replace(" ", "T")).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        for code, cell in zip(codes, row[1:]):
            cell = cell.strip()
            if cell:
                try:
                    series[code].append((ts, float(cell)))
                except ValueError:
                    pass
    return codes, series


def daily_from_hourly(points: list[tuple[datetime, float]], tz: str, since: date) -> dict[date, float]:
    """Last reading of each local day (end-of-day depth / SWE)."""
    zone = ZoneInfo(tz)
    out: dict[date, tuple[datetime, float]] = {}
    for ts, v in points:
        d = ts.astimezone(zone).date()
        if d < since or v < 0:
            continue
        if d not in out or ts > out[d][0]:
            out[d] = (ts, v)
    return {d: v for d, (_, v) in sorted(out.items())}


def collect(conn, cfg: Config) -> int:
    total = 0
    try:
        stations = fetch_stations()
        csvs = {code: parse_csv(http.get_text(DATA_URL.format(code=code))) for code in SERIES}
    except Exception as exc:
        log_run(conn, SOURCE, None, "error", 0, repr(exc))
        print(f"[{SOURCE}] {exc!r}")
        return 0
    available = set(csvs["SD"][0])
    by_code = {s["code"]: s for s in stations}
    for area in cfg.areas.values():
        pinned = area.pillow_station
        station = by_code.get(pinned) if pinned else pick_station(area, stations, available)
        if not station:
            log_run(conn, SOURCE, area.id, "skipped", 0, f"no station within {MAX_DISTANCE_KM} km")
            continue
        conn.execute(
            """INSERT OR REPLACE INTO stations VALUES (?,?,?,?,?,?,?,?)""",
            (area.id, SOURCE, station["code"], station["name"], station["lat"], station["lon"],
             station["elevation_m"], station.get("distance_km")),
        )
        today = local_today(area.timezone)
        since = today - timedelta(days=KEEP_DAYS)
        values: list[Value] = []
        for series_code, (variable, unit) in SERIES.items():
            daily = daily_from_hourly(csvs[series_code][1].get(station["code"], []), area.timezone, since)
            days = sorted(daily)
            for d in days:
                values.append(Value(area.id, d, SOURCE, station["code"], variable, daily[d], unit, "observed"))
                prev = d - timedelta(days=1)
                if prev in daily:
                    change = daily[d] - daily[prev]
                    values.append(Value(area.id, d, SOURCE, station["code"], variable.replace("_cm", "_change_cm").replace("_mm", "_change_mm"),
                                        change, unit, "observed"))
        n = upsert_values(conn, values, today)
        log_run(conn, SOURCE, area.id, "ok", n, f"{station['code']} {station['name']} {station.get('distance_km')} km")
        total += n
    return total
