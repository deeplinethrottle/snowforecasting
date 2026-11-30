"""SQLite store: one long table of daily values plus avalanche and outlook tables.

Every value is keyed by riding area and local calendar date, so a dashboard
can filter by area and any date range with one query.
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from .config import ROOT

DB_PATH = Path(os.environ.get("SNOW_DB", ROOT / "data" / "snow.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_values (
    area_id     TEXT NOT NULL,
    valid_date  TEXT NOT NULL,   -- local calendar date (YYYY-MM-DD) in the area's timezone
    source      TEXT NOT NULL,   -- open-meteo, nws, bc-pillow, eccc-rdpa, ...
    model       TEXT NOT NULL,   -- model or station id ('' when not applicable)
    variable    TEXT NOT NULL,   -- snowfall_cm, precip_mm, temp_max_c, snow_depth_cm, ...
    value       REAL,
    unit        TEXT NOT NULL,
    kind        TEXT NOT NULL,   -- forecast | observed | estimate
    issued_date TEXT NOT NULL,   -- date the value was fetched/issued; keeps forecast history for verification
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (area_id, valid_date, source, model, variable, issued_date)
);
CREATE INDEX IF NOT EXISTS idx_daily_area_date ON daily_values (area_id, valid_date);

CREATE TABLE IF NOT EXISTS avalanche (
    area_id     TEXT NOT NULL,
    valid_date  TEXT NOT NULL,
    region      TEXT,
    alpine      TEXT,
    treeline    TEXT,
    below_treeline TEXT,
    highlights  TEXT,
    url         TEXT,
    issued_at   TEXT,
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (area_id, valid_date)
);

CREATE TABLE IF NOT EXISTS outlooks (
    area_id      TEXT NOT NULL,
    period_start TEXT NOT NULL,
    period_end   TEXT NOT NULL,
    source       TEXT NOT NULL,
    variable     TEXT NOT NULL,  -- precip | temp
    category     TEXT,           -- above | near | below | none
    probability  REAL,           -- probability (%) of the stated category, when given
    anomaly      REAL,           -- anomaly vs normal, when given (mm or C)
    issued_date  TEXT NOT NULL,
    fetched_at   TEXT NOT NULL,
    PRIMARY KEY (area_id, period_start, period_end, source, variable)
);

CREATE TABLE IF NOT EXISTS stations (
    area_id    TEXT NOT NULL,
    source     TEXT NOT NULL,
    station_id TEXT NOT NULL,
    name       TEXT,
    lat        REAL,
    lon        REAL,
    elevation_m REAL,
    distance_km REAL,
    PRIMARY KEY (area_id, source, station_id)
);

CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    source      TEXT NOT NULL,
    area_id     TEXT,
    status      TEXT NOT NULL,   -- ok | error | skipped
    rows        INTEGER,
    message     TEXT
);
"""


@dataclass
class Value:
    area_id: str
    valid_date: date
    source: str
    model: str
    variable: str
    value: float | None
    unit: str
    kind: str


def now_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def upsert_values(conn: sqlite3.Connection, values: list[Value], issued_date: date) -> int:
    fetched = now_utc()
    rows = [
        (
            v.area_id,
            v.valid_date.isoformat(),
            v.source,
            v.model,
            v.variable,
            None if v.value is None else round(float(v.value), 3),
            v.unit,
            v.kind,
            issued_date.isoformat(),
            fetched,
        )
        for v in values
    ]
    conn.executemany(
        """INSERT INTO daily_values
           (area_id, valid_date, source, model, variable, value, unit, kind, issued_date, fetched_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT (area_id, valid_date, source, model, variable, issued_date)
           DO UPDATE SET value=excluded.value, unit=excluded.unit, kind=excluded.kind,
                         fetched_at=excluded.fetched_at""",
        rows,
    )
    return len(rows)


def log_run(conn, source: str, area_id: str | None, status: str, rows: int = 0, message: str = "") -> None:
    conn.execute(
        "INSERT INTO runs (started_at, source, area_id, status, rows, message) VALUES (?,?,?,?,?,?)",
        (now_utc(), source, area_id, status, rows, message[:2000]),
    )
