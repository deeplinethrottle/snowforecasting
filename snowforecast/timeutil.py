from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo


def local_today(tz: str, now: datetime | None = None) -> date:
    now = now or datetime.now(ZoneInfo("UTC"))
    return now.astimezone(ZoneInfo(tz)).date()


def to_local_date(ts: datetime, tz: str) -> date:
    return ts.astimezone(ZoneInfo(tz)).date()
