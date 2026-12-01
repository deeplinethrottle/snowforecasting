"""Members area: keep the detailed forecasts private and publish a free teaser.

The repository and its GitHub Pages site are public, so anything committed to
the `data` branch or served by Pages can be read by anyone. Once Supabase is
set up (see docs/MEMBERS.md) the collector:

  * uploads the full exports to the private Supabase bucket "members",
    which only approved members can read (row level security);
  * keeps the database (snow.db) in the private bucket "backend";
  * writes a cut-down teaser export for the public site.

Without SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY nothing here runs and the
site stays fully open, exactly as before.

    python -m snowforecast.members restore-db data/snow.db
    python -m snowforecast.members publish data          # upload + write data/public
    python -m snowforecast.members fetch-exports DIR     # full exports, e.g. for the Reel render
    python -m snowforecast.members teaser SRC DST        # teaser only, no network
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

import requests

MEMBERS_BUCKET = "members"
BACKEND_BUCKET = "backend"
DB_OBJECT = "snow.db"

# Quick picks anyone can use. Everything else needs a login.
FREE_PICKS = ["yesterday", "today", "tomorrow"]
# AI headlines talk about the coming days, so they stay members-only while the
# free view is Yesterday, Today and Tomorrow only. Set True to show one headline per area as a teaser.
SHOW_AI_HEADLINE = False
TEASER_DAILY_FIELDS = ("valid_date", "basis", "snow_cm")
TEASER_AI_FIELDS = ("id", "name", "headline", "confidence", "generated_at", "local_date")


# ---------- Teaser (pure, no network) ----------

def free_window(today: str) -> tuple[str, str]:
    """Dates the free picks need: Yesterday, Today and Tomorrow."""
    d = date.fromisoformat(today)
    return (d - timedelta(days=1)).isoformat(), (d + timedelta(days=1)).isoformat()


def teaser_summary(summary: dict) -> dict:
    areas = []
    for a in summary.get("areas", []):
        if a.get("parent"):
            continue  # riding spots are members-only
        picks = {}
        for name in FREE_PICKS:
            p = (a.get("quick_picks") or {}).get(name)
            if p:
                picks[name] = {k: p.get(k) for k in ("start", "end", "days", "days_with_data", "snow_cm", "basis")}
        areas.append({
            **{k: a.get(k) for k in ("id", "name", "spot", "province", "lat", "lon", "elevation_m", "timezone", "today")},
            "parent": None,
            "spots": [],
            "spot_count": len(a.get("spots") or []),
            "quick_picks": picks,
            "avalanche": a.get("avalanche") or [],   # safety info stays free
            "stations": a.get("stations") or [],
        })
    return {"generated_at": summary.get("generated_at"), "tier": "teaser", "free_picks": FREE_PICKS,
            "quick_picks": {k: v for k, v in (summary.get("quick_picks") or {}).items() if k in FREE_PICKS},
            "areas": areas}


def teaser_area(area: dict) -> dict:
    lo, hi = free_window(area["today"])
    daily = [{k: r.get(k) for k in TEASER_DAILY_FIELDS}
             for r in area.get("daily", []) if lo <= r.get("valid_date", "") <= hi]
    return {**{k: area.get(k) for k in ("id", "name", "today", "generated_at")}, "tier": "teaser", "daily": daily}


def teaser_ai(ai: dict, top_ids: set[str]) -> dict:
    return {"generated_at": ai.get("generated_at"), "tier": "teaser",
            "areas": [{k: x.get(k) for k in TEASER_AI_FIELDS} for x in ai.get("areas", []) if x.get("id") in top_ids]}


def write_teaser(src: Path, dst: Path) -> list[str]:
    """Build the public teaser from full exports in `src` into `dst`. Returns files written."""
    if dst.exists():
        shutil.rmtree(dst)
    (dst / "areas").mkdir(parents=True)
    out = []
    full = json.loads((src / "summary.json").read_text())
    summ = teaser_summary(full)
    (dst / "summary.json").write_text(json.dumps(summ, indent=1)); out.append("summary.json")
    top_ids = {a["id"] for a in summ["areas"]}
    for aid in sorted(top_ids):
        f = src / "areas" / f"{aid}.json"
        if f.exists():
            (dst / "areas" / f.name).write_text(json.dumps(teaser_area(json.loads(f.read_text())), indent=1))
            out.append(f"areas/{f.name}")
    ai = src / "ai" / "summary.json"
    if SHOW_AI_HEADLINE and ai.exists():
        (dst / "ai").mkdir()
        (dst / "ai" / "summary.json").write_text(json.dumps(teaser_ai(json.loads(ai.read_text()), top_ids), indent=1))
        out.append("ai/summary.json")
    geo = src / "avalanche_regions.geojson"
    if geo.exists():
        shutil.copy(geo, dst / geo.name); out.append(geo.name)
    return out


# ---------- Supabase Storage ----------

def configured() -> bool:
    return bool(os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_SERVICE_ROLE_KEY"))


def _base() -> tuple[str, dict]:
    url = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    if key.startswith("sb_"):
        # New-style secret key (sb_secret_...): not a JWT, so it only goes in the apikey header.
        return url + "/storage/v1", {"apikey": key}
    return url + "/storage/v1", {"Authorization": f"Bearer {key}", "apikey": key}


def upload(bucket: str, name: str, body: bytes, content_type: str, cache: int = 60) -> None:
    base, h = _base()
    r = requests.post(f"{base}/object/{bucket}/{name}", data=body, timeout=120,
                      headers={**h, "Content-Type": content_type, "x-upsert": "true", "Cache-Control": f"max-age={cache}"})
    if r.status_code >= 300:
        raise RuntimeError(f"upload {bucket}/{name}: HTTP {r.status_code} {r.text[:200]}")


def download(bucket: str, name: str) -> bytes | None:
    base, h = _base()
    r = requests.get(f"{base}/object/authenticated/{bucket}/{name}", headers=h, timeout=120)
    if r.status_code in (400, 404):
        return None  # Supabase answers 400 "Object not found" for a missing file
    r.raise_for_status()
    return r.content


def list_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())


def publish(data_dir: Path) -> None:
    exports = data_dir / "exports"
    db = data_dir / "snow.db"
    if db.exists():
        upload(BACKEND_BUCKET, DB_OBJECT, db.read_bytes(), "application/vnd.sqlite3")
        print(f"backend: {DB_OBJECT} {db.stat().st_size // 1024} KB")
    files = list_files(exports)
    # summary.json last, so members never see a summary pointing at files not yet uploaded.
    files.sort(key=lambda p: p.name == "summary.json" and p.parent == exports)
    for p in files:
        rel = p.relative_to(exports).as_posix()
        ctype = "application/geo+json" if p.suffix == ".geojson" else "application/json"
        upload(MEMBERS_BUCKET, rel, p.read_bytes(), ctype)
    print(f"members: {len(files)} files uploaded")
    written = write_teaser(exports, data_dir / "public")
    print(f"teaser: {len(written)} files in {data_dir / 'public'}")


def fetch_exports(dst: Path) -> int:
    """Download the full exports (members bucket) into dst, mirroring exports/."""
    base, h = _base()
    n = 0
    stack = [""]
    while stack:
        prefix = stack.pop()
        r = requests.post(f"{base}/object/list/{MEMBERS_BUCKET}", headers=h, timeout=60,
                          json={"prefix": prefix, "limit": 1000, "offset": 0})
        r.raise_for_status()
        for item in r.json():
            path = f"{prefix}{item['name']}"
            if item.get("id") is None:          # a folder
                stack.append(path + "/")
                continue
            body = download(MEMBERS_BUCKET, path)
            if body is None:
                continue
            (dst / path).parent.mkdir(parents=True, exist_ok=True)
            (dst / path).write_bytes(body)
            n += 1
    return n


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="snowforecast.members")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("restore-db"); s.add_argument("path", type=Path)
    s = sub.add_parser("publish"); s.add_argument("data_dir", type=Path)
    s = sub.add_parser("fetch-exports"); s.add_argument("dst", type=Path)
    s = sub.add_parser("teaser"); s.add_argument("src", type=Path); s.add_argument("dst", type=Path)
    a = p.parse_args(argv)
    if a.cmd == "teaser":
        print("\n".join(write_teaser(a.src, a.dst)))
        return 0
    if not configured():
        print("Supabase is not configured (SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY); skipping.")
        return 2
    if a.cmd == "restore-db":
        body = download(BACKEND_BUCKET, DB_OBJECT)
        if body is None:
            print("No database in Supabase yet.")
            return 3
        a.path.parent.mkdir(parents=True, exist_ok=True)
        a.path.write_bytes(body)
        print(f"Restored {len(body) // 1024} KB from Supabase.")
    elif a.cmd == "publish":
        publish(a.data_dir)
    elif a.cmd == "fetch-exports":
        print(f"{fetch_exports(a.dst)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
