"""Avalanche Canada public forecast danger ratings for each riding point.

Before showing ratings in branded Reels or Stories, get Avalanche Canada's
permission (see docs/SETUP.md). Collection for the dashboard is fine.
"""

from __future__ import annotations

import re
from datetime import date

from .. import http
from ..config import Config
from ..store import log_run, now_utc

SOURCE = "avalanche-canada"
URL = "https://api.avalanche.ca/forecasts/en/products/point"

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


def collect(conn, cfg: Config) -> int:
    total = 0
    for area in cfg.areas.values():
        try:
            payload = http.get_json(URL, params={"lat": area.lat, "long": area.lon})
            rows = parse(payload, area.timezone)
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
