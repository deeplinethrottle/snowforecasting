import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from snowforecast import ai_outlook
from snowforecast.config import load_config
from snowforecast.store import Value, connect, upsert_values
from snowforecast.summarize import summarize

NOW = datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc)  # Dec 2 local in every area
TODAY = date(2026, 12, 2)

SAMPLE = {
    "headline": "Big dump Thursday night",
    "outlook": "Models agree on 25-35 cm Thursday night.",
    "next_storm": {"expected": True, "start_date": "2026-12-03", "end_date": "2026-12-04",
                   "snow_low_cm": 25, "snow_high_cm": 35, "summary": "Pacific storm"},
    "best_days": [{"date": "2026-12-05", "why": "Fresh snow, light wind"}],
    "model_agreement": {"level": "high", "summary": "Close agreement", "outliers": ["NOAA GFS"]},
    "concerns": [],
    "confidence": "high",
    "social_caption": "Revy's about to get buried ❄️",
    "spots": [{"spot_id": "revelstoke_frisby", "summary": "Frisby gets the most."}],
}


class FakeMessages:
    def __init__(self, stop_reason="end_turn"):
        self.calls = []
        self.stop_reason = stop_reason

    def create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            model=kw["model"],
            content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=json.dumps(SAMPLE))],
            usage=SimpleNamespace(input_tokens=3000, output_tokens=800),
        )


def fake_client(stop_reason="end_turn"):
    msgs = FakeMessages(stop_reason)
    return SimpleNamespace(beta=SimpleNamespace(messages=msgs)), msgs


def seeded_db(tmp_path):
    cfg = load_config()
    conn = connect(tmp_path / "snow.db")
    vals = []
    for area in cfg.areas.values():
        for i in range(10):
            d = TODAY + timedelta(days=i)
            for j, model in enumerate(["gem_regional", "ecmwf_ifs025", "gfs_seamless"]):
                vals.append(Value(area.id, d, "open-meteo", model, "snowfall_cm", 5.0 + i + j * 3, "cm", "forecast"))
                vals.append(Value(area.id, d, "open-meteo", model, "temp_max_c", -4.0, "C", "forecast"))
                vals.append(Value(area.id, d, "open-meteo", model, "freezing_level_max_m", 1200.0, "m", "forecast"))
    upsert_values(conn, vals, TODAY)
    conn.commit()
    return cfg, conn


def test_brief_compares_models_in_range(tmp_path, monkeypatch):
    cfg, conn = seeded_db(tmp_path)
    monkeypatch.setattr("snowforecast.summarize.local_today", lambda tz: TODAY)
    summarize(conn, cfg)
    brief = ai_outlook.build_brief(conn, cfg, cfg.areas["revelstoke"], TODAY)
    d0 = brief["forecast_days"][0]
    assert d0["date"] == "2026-12-02" and d0["weekday"] == "Wednesday"
    assert d0["snow_cm_by_model"] == {"ECMWF IFS": 8.0, "NOAA GFS": 11.0, "RDPS (Canada 10 km)": 5.0}
    assert d0["snow_spread_cm"] == 6.0 and d0["models_reporting"] == 3
    assert d0["consensus_snow_cm"] is not None
    # RDPS is only used out to 3 days ahead.
    d5 = brief["forecast_days"][5]
    assert "RDPS (Canada 10 km)" not in d5["snow_cm_by_model"]
    json.dumps(brief)  # serialisable


def test_run_writes_skips_and_exports(tmp_path):
    cfg, conn = seeded_db(tmp_path)
    client, msgs = fake_client()
    res = ai_outlook.run(conn, cfg, client, now=NOW)
    top = [a for a in cfg.areas.values() if not a.parent]  # riding spots share their area's outlook
    assert len(res["written"]) == len(top) and not res["failed"]
    call = msgs.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_config"]["format"]["schema"] is ai_outlook.OUTLOOK_SCHEMA
    assert "<brief>" in call["messages"][0]["content"]

    # Same data an hour later: nothing is regenerated.
    res = ai_outlook.run(conn, cfg, client, now=NOW + timedelta(hours=1))
    assert len(res["skipped"]) == len(top) and len(msgs.calls) == len(top)

    path = ai_outlook.export_outlooks(conn, cfg, tmp_path / "ai")
    summary = json.loads(path.read_text())
    assert len(summary["areas"]) == len(cfg.areas)
    rev = json.loads((tmp_path / "ai" / "revelstoke.json").read_text())
    assert rev["headline"] == SAMPLE["headline"] and rev["local_date"] == "2026-12-02"
    assert "avalanche.ca" in rev["avalanche_advice"]


def test_refresh_rules():
    row = {"local_date": "2026-12-02", "brief_hash": "abc", "generated_at": NOW.isoformat()}
    assert not ai_outlook.needs_refresh(row, "abc", TODAY, NOW + timedelta(hours=20))
    assert not ai_outlook.needs_refresh(row, "new", TODAY, NOW + timedelta(hours=2))
    assert ai_outlook.needs_refresh(row, "new", TODAY, NOW + timedelta(hours=7))
    assert ai_outlook.needs_refresh(row, "abc", date(2026, 12, 3), NOW + timedelta(hours=7))
    assert ai_outlook.needs_refresh(row, "abc", TODAY, NOW, force=True)


def test_refusal_is_recorded_as_failure(tmp_path):
    cfg, conn = seeded_db(tmp_path)
    client, _ = fake_client(stop_reason="refusal")
    res = ai_outlook.run(conn, cfg, client, areas=["golden"], now=NOW)
    assert res["failed"] and "declined" in res["failed"][0]
    assert ai_outlook.latest_row(conn, "golden") is None


def test_hyder_gets_its_own_avalanche_advice(tmp_path):
    cfg, conn = seeded_db(tmp_path)
    conn.executescript(ai_outlook.AREA_DAILY + ai_outlook.AI_TABLE)
    hy = ai_outlook.build_brief(conn, cfg, cfg.areas["hyder"], TODAY)["avalanche_advice"]
    rv = ai_outlook.build_brief(conn, cfg, cfg.areas["revelstoke"], TODAY)["avalanche_advice"]
    assert "No official avalanche forecast" in hy and "avalanche.org" in hy
    assert "avalanche.ca" in rv and "avalanche.org" not in rv
    client, _ = fake_client()
    ai_outlook.run(conn, cfg, client, areas=["hyder"], now=NOW)
    ai_outlook.export_outlooks(conn, cfg, tmp_path / "ai")
    assert json.loads((tmp_path / "ai" / "hyder.json").read_text())["avalanche_advice"] == hy


def test_revelstoke_compares_its_riding_spots(tmp_path, monkeypatch):
    cfg, conn = seeded_db(tmp_path)
    monkeypatch.setattr("snowforecast.summarize.local_today", lambda tz: TODAY)
    summarize(conn, cfg)
    spots = [a.id for a in cfg.areas.values() if a.parent == "revelstoke"]
    assert {"revelstoke_frisby", "revelstoke_joss"} <= set(spots)
    brief = ai_outlook.build_brief(conn, cfg, cfg.areas["revelstoke"], TODAY)
    assert [s["spot_id"] for s in brief["riding_spots"]] == spots
    assert brief["riding_spots"][0]["days"][0]["snow_cm"] is not None
    assert ai_outlook.build_brief(conn, cfg, cfg.areas["mcbride"], TODAY)["riding_spots"] == []

    client, msgs = fake_client()
    ai_outlook.run(conn, cfg, client, now=NOW)
    assert not any("revelstoke_" in c["messages"][0]["content"].split('"area":')[1][:40] for c in msgs.calls)
    ai_outlook.export_outlooks(conn, cfg, tmp_path / "ai")
    frisby = json.loads((tmp_path / "ai" / "revelstoke_frisby.json").read_text())
    assert frisby["outlook_for"] == "revelstoke" and frisby["spot_summary"] == "Frisby gets the most."
    assert frisby["headline"] == SAMPLE["headline"]
