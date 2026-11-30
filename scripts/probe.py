"""Check every upstream endpoint and print what comes back.

Run in CI (GitHub Actions) so each source can be verified against live data.
Output goes to stdout and to GitHub notice annotations.
"""

from __future__ import annotations

import json
import os
import re
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from snowforecast import http  # noqa: E402

RESULTS: list[str] = []


def note(title: str, text: str) -> None:
    text = text[:3500]
    print(f"===== {title}\n{text}\n")
    RESULTS.append(f"## {title}\n{text}")


def probe(title):
    def deco(fn):
        try:
            note(title, fn())
        except Exception:
            note(title + " FAILED", traceback.format_exc()[-1500:])
        return fn
    return deco


@probe("open-meteo")
def _():
    from snowforecast.config import load_config
    from snowforecast.sources import openmeteo
    cfg = load_config()
    a = cfg.areas["revelstoke"]
    p = openmeteo.fetch(a, list(cfg.models))
    d = p["daily"]
    lines = [f"elev={p.get('elevation')} tz={p.get('timezone')} days={len(d['time'])} {d['time'][0]}..{d['time'][-1]}"]
    for k, v in d.items():
        if k.startswith("snowfall_sum"):
            lines.append(f"{k}: {v[:8]}")
    lines.append("hourly keys: " + ", ".join(p.get("hourly", {}).keys()))
    return "\n".join(lines)


@probe("nws hyder")
def _():
    h = {"Accept": "application/geo+json"}
    p = http.get_json("https://api.weather.gov/points/55.9800,-130.0500", headers=h)
    url = p["properties"]["forecastGridData"]
    g = http.get_json(url, headers=h)["properties"]
    s = g.get("snowfallAmount", {})
    return f"grid={url}\nuom={s.get('uom')}\nsnow={json.dumps(s.get('values', [])[:6])}\ntemp uom={g.get('maxTemperature',{}).get('uom')} wind uom={g.get('windSpeed',{}).get('uom')}"


@probe("avalanche canada")
def _():
    out = []
    for name, lat, lon in [("revelstoke", 51.055, -118.07), ("hyder", 56.08, -130.07), ("whistler", 50.07, -123.19)]:
        p = http.get_json("https://api.avalanche.ca/forecasts/en/products/point", params={"lat": lat, "long": lon})
        r = p.get("report") or {}
        out.append(f"{name}: keys={list(p.keys())} title={r.get('title')} issued={r.get('dateIssued')} url={p.get('url')}")
        out.append("  danger[0]=" + json.dumps((r.get("dangerRatings") or [None])[0])[:600])
    return "\n".join(out)


@probe("eccc rdpa")
def _():
    from datetime import date, timedelta
    from snowforecast.sources import eccc_rdpa
    out = []
    caps = http.get_text("https://geo.weather.gc.ca/geomet", params={
        "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetCapabilities", "LAYER": "RDPA.24F_PR"})
    m = re.search(r'<Dimension name="time"[^>]*>([^<]+)<', caps)
    out.append("time dim: " + (m.group(0)[:300] if m else caps[:500]))
    for back in (1, 2):
        day = date.today() - timedelta(days=back)
        try:
            out.append(f"{day}: {eccc_rdpa.query(51.055, -118.07, eccc_rdpa.window_end(day))}")
        except Exception as e:
            out.append(f"{day}: {e!r}")
    return "\n".join(out)


@probe("bc pillows")
def _():
    from snowforecast.sources import bc_pillows
    out = []
    try:
        raw = http.get_json(bc_pillows.STATIONS_WFS, params={
            "service": "WFS", "version": "2.0.0", "request": "GetFeature",
            "typeName": bc_pillows.STATIONS_LAYER, "outputFormat": "json", "srsName": "EPSG:4326", "count": 2})
        out.append("wfs sample: " + json.dumps(raw.get("features", [])[:1])[:800])
    except Exception as e:
        out.append(f"wfs failed: {e!r}")
    txt = http.get_text(bc_pillows.DATA_URL.format(code="SD"))
    lines = txt.splitlines()
    out.append(f"SD.csv rows={len(lines)} header={lines[0][:600]}")
    out.append("last row: " + lines[-1][:300])
    return "\n".join(out)


@probe("eccc outlook layers")
def _():
    caps = http.get_text("https://geo.weather.gc.ca/geomet", params={
        "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetCapabilities", "LAYER": "CanSIPS"})
    names = re.findall(r"<Name>([^<]+)</Name>", caps)
    keep = [n for n in names if re.search(r"CanSIPS|GEPS.*(WEEK|MONTH)|S2S|SEAS", n, re.I)]
    return f"total names={len(names)}\n" + "\n".join(keep[:120])


@probe("open-meteo seasonal")
def _():
    p = http.get_json("https://seasonal-api.open-meteo.com/v1/seasonal", params={
        "latitude": 51.055, "longitude": -118.07, "daily": "precipitation_sum,temperature_2m_max"})
    return json.dumps(p)[:1200]


if __name__ == "__main__":
    out = os.environ.get("GITHUB_STEP_SUMMARY")
    if out:
        with open(out, "a") as fh:
            fh.write("\n\n".join(RESULTS))
    # Notice annotations are readable through the checks API.
    for chunk in RESULTS:
        title = chunk.splitlines()[0][3:]
        body = chunk.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print(f"::notice title={title}::{body}")
