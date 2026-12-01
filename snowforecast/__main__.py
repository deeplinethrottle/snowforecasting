"""Command line: python -m snowforecast [collect|summarize|export|run|status]."""

from __future__ import annotations

import argparse
import sys
import time

from .config import load_config
from . import avalanche_map
from .export import EXPORT_DIR, export
from .sources import avalanche, bc_pillows, eccc_rdpa, nws, openmeteo, outlook
from .store import connect
from .summarize import summarize

SOURCES = {
    "open-meteo": openmeteo.collect,
    "nws": nws.collect,
    "bc-pillow": bc_pillows.collect,
    "eccc-rdpa": eccc_rdpa.collect,
    "avalanche-canada": avalanche.collect,
    "outlook": outlook.collect,
}


def cmd_collect(conn, cfg, only: list[str] | None) -> int:
    failures = 0
    for name, fn in SOURCES.items():
        if only and name not in only:
            continue
        t = time.time()
        try:
            n = fn(conn, cfg)
            print(f"{name}: {n} rows in {time.time() - t:.1f}s")
        except Exception as exc:
            failures += 1
            print(f"{name}: FAILED {exc!r}")
        conn.commit()
    return failures


def cmd_status(conn) -> None:
    rows = conn.execute(
        """SELECT source, area_id, status, rows, message FROM runs
           WHERE id IN (SELECT MAX(id) FROM runs GROUP BY source, COALESCE(area_id, ''))
           ORDER BY source, area_id"""
    ).fetchall()
    for r in rows:
        print(f"{r['source']:<18} {r['area_id'] or '-':<12} {r['status']:<8} {r['rows'] or 0:>5}  {(r['message'] or '')[:120]}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="snowforecast")
    p.add_argument("command", choices=["collect", "summarize", "export", "run", "status"])
    p.add_argument("--only", nargs="*", help="limit collect to these sources")
    args = p.parse_args(argv)
    cfg = load_config()
    conn = connect()
    failures = 0
    if args.command in ("collect", "run"):
        failures = cmd_collect(conn, cfg, args.only)
    if args.command in ("summarize", "run"):
        print(f"summarize: {summarize(conn, cfg)} area-days")
        conn.commit()
    if args.command in ("export", "run"):
        print(f"export: {export(conn, cfg)}")
        try:
            print(f"avalanche-map: {avalanche_map.export(cfg, EXPORT_DIR)}")
        except Exception as exc:
            print(f"avalanche-map: FAILED {exc!r}")
    if args.command in ("status", "run"):
        cmd_status(conn)
    conn.close()
    # Fail the run only if every source failed, so one flaky site does not block the rest.
    return 1 if failures == len(SOURCES) else 0


if __name__ == "__main__":
    sys.exit(main())
