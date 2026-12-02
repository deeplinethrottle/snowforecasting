from datetime import date, datetime, timezone

from snowforecast.config import children, load_config
from snowforecast.ranges import quick_pick
from snowforecast.sources import bc_pillows, nws, openmeteo
from snowforecast.store import Value, connect, upsert_values
from snowforecast.summarize import confidence, summarize_area, AREA_DAILY
from snowforecast.export import range_summary

TODAY = date(2026, 12, 2)  # a Wednesday


def test_quick_picks():
    assert quick_pick("yesterday", TODAY) == (date(2026, 12, 1),) * 2
    assert quick_pick("this_week", TODAY) == (date(2026, 11, 30), date(2026, 12, 6))
    assert quick_pick("next_week", TODAY) == (date(2026, 12, 7), date(2026, 12, 13))
    assert quick_pick("this_month", TODAY) == (date(2026, 12, 1), date(2026, 12, 31))
    assert quick_pick("next_month", TODAY) == (date(2027, 1, 1), date(2027, 1, 31))


def test_config_loads_all_areas():
    cfg = load_config()
    top = {a.id for a in cfg.areas.values() if not a.parent}
    assert top == {"revelstoke", "golden", "valemount", "blue_river", "mcbride", "sicamous", "whistler", "hyder"}
    assert {a.id for a in children(cfg, "revelstoke")} == {"revelstoke_boulder", "revelstoke_frisby", "revelstoke_joss"}
    assert {a.id for a in children(cfg, "golden")} == {"golden_quartz", "golden_silent_pass", "golden_gorman"}
    assert {a.id for a in children(cfg, "valemount")} == {"valemount_clemina", "valemount_allan"}
    assert cfg.areas["hyder"].nws_point is not None


def test_openmeteo_parse_multi_model():
    cfg = load_config()
    area = cfg.areas["revelstoke"]
    payload = {
        "daily": {
            "time": ["2026-12-01", "2026-12-02"],
            "snowfall_sum_gem_global": [1.0, 12.5],
            "snowfall_sum_ecmwf_ifs025": [None, 8.0],
            "temperature_2m_max_gem_global": [-3, -5],
        },
        "hourly": {
            "time": ["2026-12-02T00:00", "2026-12-02T01:00"],
            "freezing_level_height_gem_global": [900, 1200],
        },
    }
    vals = openmeteo.parse(area, payload, ["gem_global", "ecmwf_ifs025"], TODAY)
    snow = {(v.model, v.valid_date): (v.value, v.kind) for v in vals if v.variable == "snowfall_cm"}
    assert snow[("gem_global", date(2026, 12, 1))] == (1.0, "estimate")
    assert snow[("gem_global", TODAY)] == (12.5, "forecast")
    assert ("ecmwf_ifs025", date(2026, 12, 1)) not in snow
    fz = {v.variable: v.value for v in vals if v.variable.startswith("freezing")}
    assert fz == {"freezing_level_min_m": 900, "freezing_level_max_m": 1200}


def test_nws_spreads_accumulation_over_days():
    grid = {"properties": {"snowfallAmount": {"uom": "wmoUnit:mm", "values": [
        # 12 h of snow starting 6 pm on Dec 2 (UTC-8): 6 h on Dec 2, 6 h on Dec 3
        {"validTime": "2026-12-03T02:00:00+00:00/PT12H", "value": 120.0},
    ]}}}
    vals = nws.parse_grid("hyder", grid, "Etc/GMT+8", TODAY)
    got = {v.valid_date: round(v.value, 2) for v in vals}
    assert got == {date(2026, 12, 2): 6.0, date(2026, 12, 3): 6.0}
    assert nws.parse_duration("P1DT6H").total_seconds() == 30 * 3600


def test_pillow_csv_and_daily():
    text = "DATE(UTC),2A06P Mount Revelstoke,1A01P Yellowhead Lake\n" \
           "2026-12-01 07:00,100,50\n2026-12-01 20:00,110,\n2026-12-02 20:00,125,52\n"
    codes, series = bc_pillows.parse_csv(text)
    assert codes == ["2A06P", "1A01P"]
    daily = bc_pillows.daily_from_hourly(series["2A06P"], "Etc/GMT+8", date(2026, 11, 1))
    assert daily == {date(2026, 11, 30): 100.0, date(2026, 12, 1): 110.0, date(2026, 12, 2): 125.0}


def test_confidence():
    assert confidence([10, 11, 12]) == "high"
    assert confidence([8, 15]) == "medium"
    assert confidence([0, 30]) == "low"


def test_summarize_and_range(tmp_path):
    cfg = load_config()
    conn = connect(tmp_path / "t.db")
    conn.executescript(AREA_DAILY)
    vals = [
        Value("mcbride", TODAY, "open-meteo", "gem_global", "snowfall_cm", 10, "cm", "forecast"),
        Value("mcbride", TODAY, "open-meteo", "ecmwf_ifs025", "snowfall_cm", 20, "cm", "forecast"),
        Value("mcbride", date(2026, 12, 1), "open-meteo", "gem_global", "snowfall_cm", 4, "cm", "estimate"),
        Value("mcbride", date(2026, 12, 1), "bc-pillow", "2A06P", "snow_depth_change_cm", 7, "cm", "observed"),
    ]
    upsert_values(conn, vals, TODAY)
    summarize_area(conn, cfg, "mcbride", TODAY)
    rows = {r["valid_date"]: dict(r) for r in conn.execute("SELECT * FROM area_daily")}
    today = rows[TODAY.isoformat()]
    # weights: gdps 1.0, ecmwf 1.5 -> (10 + 30) / 2.5 = 16
    assert today["snow_cm"] == 16.0 and today["snow_low_cm"] == 10 and today["snow_high_cm"] == 20
    assert rows["2026-12-01"]["basis"] == "observed" and rows["2026-12-01"]["snow_cm"] == 7
    rs = range_summary(list(rows.values()), [], date(2026, 12, 1), date(2026, 12, 2))
    assert rs["snow_cm"] == 23.0 and rs["days_with_data"] == 2


def test_outlook_categorize():
    from snowforecast.sources.outlook import categorize
    cat, p, probs = categorize([10, 200, 210, 220, 230], lower=50, upper=150)
    assert cat == "above" and p == 80.0 and probs["below"] == 20.0
    cat, _, _ = categorize([10, 100, 200], lower=50, upper=150)
    assert cat == "none"


def test_parent_pools_spot_models(tmp_path):
    cfg = load_config()
    conn = connect(tmp_path / "t.db")
    conn.executescript(AREA_DAILY)
    vals = [
        # The parent's own point is ignored once it has spots.
        Value("revelstoke", TODAY, "open-meteo", "gem_global", "snowfall_cm", 99, "cm", "forecast"),
        Value("revelstoke_boulder", TODAY, "open-meteo", "gem_global", "snowfall_cm", 10, "cm", "forecast"),
        Value("revelstoke_frisby", TODAY, "open-meteo", "gem_global", "snowfall_cm", 20, "cm", "forecast"),
        Value("revelstoke_joss", TODAY, "open-meteo", "gem_global", "snowfall_cm", 30, "cm", "forecast"),
    ]
    upsert_values(conn, vals, TODAY)
    summarize_area(conn, cfg, "revelstoke", TODAY)
    row = dict(conn.execute("SELECT * FROM area_daily WHERE area_id='revelstoke'").fetchone())
    assert (row["snow_cm"], row["snow_low_cm"], row["snow_high_cm"], row["models_used"]) == (20.0, 10, 30, 3)


def test_avalanche_map_keeps_nearby_regions_with_ratings():
    from snowforecast.avalanche_map import build
    from snowforecast.config import load_config

    cfg = load_config()
    square = lambda x, y: {"type": "Polygon", "coordinates": [[[x, y], [x + 1, y], [x + 1, y + 1], [x, y + 1], [x, y]]]}
    areas = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "near", "geometry": square(-118.5, 50.8)},
        {"type": "Feature", "id": "far", "geometry": square(-70.0, 45.0)},
    ]}
    products = [{"area": {"id": "near"}, "url": "https://avalanche.ca/x",
                 "report": {"title": "North Columbia", "dangerRatings": [
                     {"date": {"value": "2026-12-01T00:00:00Z"},
                      "ratings": {"alp": {"rating": {"value": "considerable"}}, "tln": {"rating": {"value": "moderate"}},
                                  "btl": {"rating": {"value": "low"}}}}]}}]
    geo = build(areas, products, cfg)
    assert [f["properties"]["id"] for f in geo["features"]] == ["near"]
    p = geo["features"][0]["properties"]
    assert p["title"] == "North Columbia" and p["url"] == "https://avalanche.ca/x"
    assert p["days"] == [{"date": "2026-12-01", "alpine": "considerable", "treeline": "moderate", "below_treeline": "low"}]


def test_avalanche_nearest_region_for_points_just_outside():
    from snowforecast.sources.avalanche import nearest_product, distance_km
    square = {"type": "Polygon", "coordinates": [[[-117.0, 51.0], [-116.9, 51.0], [-116.9, 51.1], [-117.0, 51.1], [-117.0, 51.0]]]}
    geo = {"features": [{"id": "dogtooth", "geometry": square}]}
    products = [{"area": {"id": "dogtooth"}, "url": "https://avalanche.ca/forecasts/abc_dogtooth",
                 "report": {"title": "Dogtooth"}}]
    # About 2 km west of the region: use it, with the distance
    product, km = nearest_product(51.05, -117.03, geo, products)
    assert product["report"]["title"] == "Dogtooth" and 1.5 < km < 2.5
    assert abs(distance_km(51.05, -117.03, square) - km) < 1e-9
    # 50 km away: no region rather than a misleading one
    assert nearest_product(51.5, -117.0, geo, products) is None
