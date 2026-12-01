import json
import subprocess
import sys
from pathlib import Path

from snowforecast.members import FREE_PICKS, free_window, teaser_ai, teaser_area, teaser_summary, write_teaser


def full_summary():
    pick = {"start": "2026-12-01", "end": "2026-12-01", "days": 1, "days_with_data": 1,
            "snow_cm": 5.0, "snow_low_cm": 1.0, "snow_high_cm": 9.0, "basis": ["forecast"]}
    names = ["yesterday", "today", "tomorrow", "this_week", "next_week", "this_month", "next_month"]
    area = {"id": "revelstoke", "name": "Revelstoke", "spot": "x", "province": "BC", "lat": 1, "lon": 2,
            "elevation_m": 1900, "timezone": "America/Vancouver", "today": "2026-12-02", "parent": None,
            "spots": ["revelstoke_frisby"], "today_conditions": {"snow_cm": 3, "freezing_level_m": 1200},
            "quick_picks": {n: dict(pick) for n in names}, "avalanche": [{"alpine": "high"}],
            "outlooks": [{"category": "above"}], "stations": []}
    spot = {**area, "id": "revelstoke_frisby", "parent": "revelstoke", "spots": []}
    return {"generated_at": "t", "quick_picks": {n: n.title() for n in names}, "areas": [area, spot]}


def test_free_window_covers_this_week_and_tomorrow():
    assert free_window("2026-12-02") == ("2026-11-30", "2026-12-06")   # Wednesday
    assert free_window("2026-11-30") == ("2026-11-29", "2026-12-06")   # Monday: yesterday is Sunday
    assert free_window("2026-12-06") == ("2026-11-30", "2026-12-07")   # Sunday: tomorrow is next Monday


def test_teaser_summary_drops_members_content():
    t = teaser_summary(full_summary())
    assert [a["id"] for a in t["areas"]] == ["revelstoke"]            # no riding spots
    a = t["areas"][0]
    assert a["spot_count"] == 1 and a["spots"] == []
    assert set(a["quick_picks"]) == set(FREE_PICKS)                    # no next week / months
    assert "snow_high_cm" not in a["quick_picks"]["today"]             # no model ranges
    assert "today_conditions" not in a and "outlooks" not in a
    assert a["avalanche"] == [{"alpine": "high"}]                      # safety info stays free


def test_teaser_area_and_ai():
    rows = [{"valid_date": d, "basis": "forecast", "snow_cm": 1, "snow_high_cm": 4, "wind_max_kmh": 9}
            for d in ["2026-11-20", "2026-11-30", "2026-12-06", "2026-12-07"]]
    t = teaser_area({"id": "revelstoke", "name": "R", "today": "2026-12-02", "daily": rows})
    assert [r["valid_date"] for r in t["daily"]] == ["2026-11-30", "2026-12-06"]
    assert set(t["daily"][0]) == {"valid_date", "basis", "snow_cm"}
    ai = teaser_ai({"areas": [{"id": "revelstoke", "headline": "h", "outlook": "secret", "best_days": [1]},
                              {"id": "revelstoke_frisby", "headline": "spot"}]}, {"revelstoke"})
    assert ai["areas"] == [{"id": "revelstoke", "name": None, "headline": "h", "confidence": None,
                            "generated_at": None, "local_date": None}]


def test_write_teaser_cli(tmp_path: Path):
    src = tmp_path / "exports"
    (src / "areas").mkdir(parents=True)
    (src / "ai").mkdir()
    (src / "summary.json").write_text(json.dumps(full_summary()))
    for aid in ("revelstoke", "revelstoke_frisby"):
        (src / "areas" / f"{aid}.json").write_text(json.dumps({"id": aid, "today": "2026-12-02", "daily": []}))
    (src / "ai" / "summary.json").write_text(json.dumps({"areas": [{"id": "revelstoke", "outlook": "secret"}]}))
    files = write_teaser(src, tmp_path / "public")
    assert sorted(files) == ["ai/summary.json", "areas/revelstoke.json", "summary.json"]
    assert "secret" not in (tmp_path / "public" / "ai" / "summary.json").read_text()
    # Without Supabase settings the network commands refuse politely instead of crashing.
    r = subprocess.run([sys.executable, "-m", "snowforecast.members", "restore-db", str(tmp_path / "x.db")],
                       capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
    assert r.returncode == 2
