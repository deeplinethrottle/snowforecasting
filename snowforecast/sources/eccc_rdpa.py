"""ECCC Regional Deterministic Precipitation Analysis (RDPA / CaPA) via MSC GeoMet.

Observed 24 h precipitation on a 10 km grid that blends gauges, radar and the
model. Used for "Yesterday": the summary turns it into estimated new snow when
it was cold enough at riding elevation. Open data, no key.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from .. import http
from ..config import Config
from ..store import Value, log_run, upsert_values
from ..timeutil import local_today

SOURCE = "eccc-rdpa"
WMS = "https://geo.weather.gc.ca/geomet"
LAYER = "RDPA.24F_PR"
DAYS_BACK = 3


def query(lat: float, lon: float, valid: datetime) -> float | None:
    d = 0.05
    params = {
        "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetFeatureInfo",
        "LAYERS": LAYER, "QUERY_LAYERS": LAYER, "INFO_FORMAT": "application/json",
        "CRS": "EPSG:4326", "BBOX": f"{lat - d},{lon - d},{lat + d},{lon + d}",
        "WIDTH": 3, "HEIGHT": 3, "I": 1, "J": 1,
        "TIME": valid.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    payload = http.get_json(WMS, params=params)
    for f in payload.get("features", []):
        v = (f.get("properties") or {}).get("value")
        if v not in (None, "", "nodata"):
            return float(v)
    return None


def window_end(local_day: date) -> datetime:
    """The analysis valid at 12 UTC the next morning covers most of a western-Canada day."""
    return datetime.combine(local_day + timedelta(days=1), time(12), tzinfo=timezone.utc)


def collect(conn, cfg: Config) -> int:
    total = 0
    for area in cfg.areas.values():
        today = local_today(area.timezone)
        values = []
        errors = []
        for back in range(1, DAYS_BACK + 1):
            day = today - timedelta(days=back)
            try:
                v = query(area.lat, area.lon, window_end(day))
            except Exception as exc:
                errors.append(f"{day}: {exc!r}")
                continue
            if v is not None:
                values.append(Value(area.id, day, SOURCE, "rdpa-24h", "precip_obs_mm", v, "mm", "observed"))
        n = upsert_values(conn, values, today)
        status = "ok" if values else "error"
        log_run(conn, SOURCE, area.id, status, n, "; ".join(errors))
        if errors:
            print(f"[{SOURCE}] {area.id}: {errors[0]}")
        total += n
    return total
