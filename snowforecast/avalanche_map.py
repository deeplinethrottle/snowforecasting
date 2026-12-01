"""Avalanche Canada forecast regions with today's danger ratings, for the dashboard map.

Writes data/exports/avalanche_regions.geojson: one polygon per forecast region
near our riding areas, with the alpine / treeline / below-treeline rating for
each forecast day and a link to the bulletin. Optional: if Avalanche Canada is
unreachable the map simply has no danger layer.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import http
from .config import Config

AREAS_URL = "https://api.avalanche.ca/forecasts/en/areas"
PRODUCTS_URL = "https://api.avalanche.ca/forecasts/en/products"
MARGIN_DEG = 3.0  # keep regions within this many degrees of a riding area


def _rating(r) -> str | None:
    if not r:
        return None
    v = r.get("rating") if isinstance(r, dict) else r
    if isinstance(v, dict):
        v = v.get("value")
    return v or None


def _round(coords):
    if isinstance(coords, (int, float)):
        return round(coords, 3)
    return [_round(c) for c in coords]


def _points(coords):
    if coords and isinstance(coords[0], (int, float)):
        yield coords
    else:
        for c in coords:
            yield from _points(c)


def build(areas_geo: dict, products: list, cfg: Config) -> dict:
    by_area = {}
    for p in products if isinstance(products, list) else products.get("products", []):
        area_id = (p.get("area") or {}).get("id")
        report = p.get("report") or {}
        if not area_id:
            continue
        days = []
        for d in report.get("dangerRatings") or []:
            when = ((d.get("date") or {}).get("value") or "")[:10]
            r = d.get("ratings") or {}
            if when:
                days.append({"date": when, "alpine": _rating(r.get("alp")),
                             "treeline": _rating(r.get("tln")), "below_treeline": _rating(r.get("btl"))})
        by_area[area_id] = {"title": report.get("title"), "url": p.get("url"), "days": days}

    lats = [a.lat for a in cfg.areas.values()]
    lons = [a.lon for a in cfg.areas.values()]
    box = (min(lats) - MARGIN_DEG, max(lats) + MARGIN_DEG, min(lons) - MARGIN_DEG, max(lons) + MARGIN_DEG)
    features = []
    for f in areas_geo.get("features", []):
        geom = f.get("geometry") or {}
        pts = list(_points(geom.get("coordinates") or []))
        if not pts or not any(box[0] <= y <= box[1] and box[2] <= x <= box[3] for x, y in pts):
            continue
        fid = f.get("id") or (f.get("properties") or {}).get("id")
        info = by_area.get(fid, {})
        features.append({
            "type": "Feature",
            "geometry": {"type": geom.get("type"), "coordinates": _round(geom.get("coordinates"))},
            "properties": {"id": fid, "title": info.get("title"), "url": info.get("url"), "days": info.get("days", [])},
        })
    return {"type": "FeatureCollection", "features": features}


def export(cfg: Config, out_dir: Path) -> str:
    geo = build(http.get_json(AREAS_URL), http.get_json(PRODUCTS_URL), cfg)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "avalanche_regions.geojson").write_text(json.dumps(geo, separators=(",", ":")))
    rated = sum(1 for f in geo["features"] if f["properties"]["days"])
    return f"{len(geo['features'])} regions, {rated} with ratings"
