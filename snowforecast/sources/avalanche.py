"""Avalanche Canada public forecast danger ratings for each riding point.

Before showing ratings in branded Reels or Stories, get Avalanche Canada's
permission (see docs/SETUP.md). Collection for the dashboard is fine.
"""

from __future__ import annotations

import math
import re
from datetime import date

from .. import http
from ..config import DEFAULT_AVALANCHE_ADVICE, Config
from ..store import log_run, now_utc

SOURCE = "avalanche-canada"
URL = "https://api.avalanche.ca/forecasts/en/products/point"
AREAS_URL = "https://api.avalanche.ca/forecasts/en/areas"
PRODUCTS_URL = "https://api.avalanche.ca/forecasts/en/products"
# A riding point that sits just outside every forecast region (often a valley
# floor or trailhead) uses the nearest region within this distance, labelled
# as the nearest region. Farther away it gets no rating at all.
NEAREST_MAX_KM = 15.0

_TAGS = re.compile(r"<[^>]+>")


def _rating(r: dict | None) -> str | None:
    if not r:
        return None
    rating = r.get("rating") or {}
    value = rating.get("value") if isinstance(rating, dict) else rating
    return value or None


def parse(payload: dict, tz: str) -> list[dict]:
    report = payload.get("report") or {}
    owner = payload.get("owner") or {}
    region = report.get("title") or owner.get("display")
    highlights = _TAGS.sub("", report.get("highlights") or "").strip() or None
    rows = []
    for day in report.get("dangerRatings") or []:
        when = (day.get("date") or {}).get("value")
        if not when:
            continue
        # Dates come as midnight UTC of the forecast day; keep the calendar date.
        d = date.fromisoformat(when[:10]) if len(when) >= 10 else None
        if d is None:
            continue
        ratings = day.get("ratings") or {}
        rows.append({
            "valid_date": d.isoformat(),
            "region": region,
            "alpine": _rating(ratings.get("alp")),
            "treeline": _rating(ratings.get("tln")),
            "below_treeline": _rating(ratings.get("btl")),
            "highlights": highlights,
            "url": payload.get("url"),
            "issued_at": report.get("dateIssued"),
        })
    return rows


def _rings(geom: dict):
    polys = [geom.get("coordinates") or []] if geom.get("type") == "Polygon" else geom.get("coordinates") or []
    for poly in polys:
        yield from poly


def distance_km(lat: float, lon: float, geom: dict) -> float:
    """Approximate distance from a point to a region's boundary, in km."""
    kx, ky = 111.32 * math.cos(math.radians(lat)), 110.57
    best = math.inf
    for ring in _rings(geom):
        pts = [((x - lon) * kx, (y - lat) * ky) for x, y, *_ in ring]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            dx, dy = bx - ax, by - ay
            t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
            best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


def nearest_product(lat: float, lon: float, areas_geo: dict, products, max_km: float = NEAREST_MAX_KM):
    """The forecast product of the closest region within max_km, with its distance."""
    by_area = {(p.get("area") or {}).get("id"): p
               for p in (products if isinstance(products, list) else products.get("products", []))}
    best = None
    for f in areas_geo.get("features", []):
        fid = f.get("id") or (f.get("properties") or {}).get("id")
        if fid not in by_area:
            continue
        d = distance_km(lat, lon, f.get("geometry") or {})
        if d <= max_km and (best is None or d < best[1]):
            best = (by_area[fid], d)
    return best


def collect(conn, cfg: Config) -> int:
    total = 0
    regions = None  # (areas geojson, products), fetched only if a point needs the nearest region
    for area in cfg.areas.values():
        try:
            payload = http.get_json(URL, params={"lat": area.lat, "long": area.lon})
            rows = parse(payload, area.timezone)
            # Areas with their own avalanche advice (Hyder) keep it instead of borrowing a nearby region.
            if not rows and area.avalanche_advice == DEFAULT_AVALANCHE_ADVICE:
                if regions is None:
                    regions = (http.get_json(AREAS_URL), http.get_json(PRODUCTS_URL))
                hit = nearest_product(area.lat, area.lon, *regions)
                if hit:
                    product, km = hit
                    rows = parse(product, area.timezone)
                    for r in rows:
                        r["region"] = f"{r['region']} (nearest region, {km:.0f} km away)"
            fetched = now_utc()
            for r in rows:
                conn.execute(
                    """INSERT INTO avalanche (area_id, valid_date, region, alpine, treeline, below_treeline,
                                              highlights, url, issued_at, fetched_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT (area_id, valid_date) DO UPDATE SET
                         region=excluded.region, alpine=excluded.alpine, treeline=excluded.treeline,
                         below_treeline=excluded.below_treeline, highlights=excluded.highlights,
                         url=excluded.url, issued_at=excluded.issued_at, fetched_at=excluded.fetched_at""",
                    (area.id, r["valid_date"], r["region"], r["alpine"], r["treeline"], r["below_treeline"],
                     r["highlights"], r["url"], r["issued_at"], fetched),
                )
            status = "ok" if rows else "skipped"
            log_run(conn, SOURCE, area.id, status, len(rows), "" if rows else "no forecast for this point")
            total += len(rows)
        except Exception as exc:
            log_run(conn, SOURCE, area.id, "error", 0, repr(exc))
            print(f"[{SOURCE}] {area.id}: {exc!r}")
    return total
