"""Dashboard quick-pick date ranges, all inclusive and in the area's local time."""

from __future__ import annotations

import calendar
from datetime import date, timedelta

QUICK_PICKS = ["yesterday", "today", "tomorrow", "this_week", "next_week", "this_month", "next_month"]
LABELS = {
    "yesterday": "Yesterday", "today": "Today", "tomorrow": "Tomorrow",
    "this_week": "This Week", "next_week": "Next Week",
    "this_month": "This Month", "next_month": "Next Month",
}


def _month_end(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def quick_pick(name: str, today: date) -> tuple[date, date]:
    """Weeks run Monday to Sunday."""
    if name == "yesterday":
        d = today - timedelta(days=1)
        return d, d
    if name == "today":
        return today, today
    if name == "tomorrow":
        d = today + timedelta(days=1)
        return d, d
    monday = today - timedelta(days=today.weekday())
    if name == "this_week":
        return monday, monday + timedelta(days=6)
    if name == "next_week":
        return monday + timedelta(days=7), monday + timedelta(days=13)
    if name == "this_month":
        return today.replace(day=1), _month_end(today)
    if name == "next_month":
        first = _month_end(today) + timedelta(days=1)
        return first, _month_end(first)
    raise ValueError(f"unknown quick pick {name!r}")


def all_picks(today: date) -> dict[str, tuple[date, date]]:
    return {name: quick_pick(name, today) for name in QUICK_PICKS}
