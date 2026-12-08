import json
from datetime import date, timedelta

import pytest

PIL = pytest.importorskip("PIL")

from snowforecast.social.caption import build_caption, caption_marker  # noqa: E402
from snowforecast.social.data import SocialConfig, build_report, clean_text, load_social_config  # noqa: E402
from snowforecast.social.render import H, W, render_reel, render_story  # noqa: E402

TODAY = date(2026, 12, 1)


def _daily(snow, avy="considerable"):
    return [{"valid_date": (TODAY + timedelta(days=i)).isoformat(), "snow_cm": s, "snow_low_cm": s / 2,
             "snow_high_cm": s * 2, "confidence": "medium", "temp_max_c": -3, "temp_min_c": -8,
             "gust_max_kmh": 20, "freezing_level_m": 1000 + 100 * i, "avy_alpine": avy, "avy_treeline": "moderate", "avy_below_treeline": "low"}
            for i, s in enumerate(snow)]


@pytest.fixture
def exports(tmp_path):
    (tmp_path / "areas").mkdir()
    (tmp_path / "ai").mkdir()
    areas = {
        "revelstoke": ("Revelstoke", None, ["revelstoke_joss"], [10, 2, 3, 0, 0]),
        "revelstoke_joss": ("Joss Mountain", "revelstoke", [], [12, 2, 3, 0, 0]),
        "golden": ("Golden", None, [], [1, 0, 0, 0, 20]),
    }
    for aid, (name, parent, spots, snow) in areas.items():
        (tmp_path / "areas" / f"{aid}.json").write_text(json.dumps({
            "id": aid, "name": name, "spot": name, "province": "BC", "today": TODAY.isoformat(),
            "parent": parent, "spots": spots, "daily": _daily(snow)}))
    (tmp_path / "ai" / "revelstoke.json").write_text(json.dumps({
        "headline": "Avalanche danger Considerable, big snow Tuesday",
        "social_caption": "Revy is getting a fresh coat 🏔️",
        "best_days": [{"date": "2026-12-02", "why": "x"}],
        "model_agreement": {"level": "high"}}))
    (tmp_path / "ai" / "summary.json").write_text("{}")
    (tmp_path / "summary.json").write_text(json.dumps({"generated_at": "2026-12-01T12:00:00+00:00", "areas": []}))
    return tmp_path


def cfg(**kw):
    base = dict(areas=["revelstoke", "golden"], window_days=3, chart_days=5, hashtags=["DeepLineThrottle", "#sledding"],
                footer="AI summary.", safety="Check avalanche.ca.", dashboard_url="example.org")
    base.update(kw)
    return SocialConfig(**base)


def test_repo_config_loads():
    c = load_social_config()
    assert c.show_avalanche_ratings is False
    assert c.hashtags == ["snow", "snowmobile", "braap", "sendit", "respectthesend"]
    assert "revelstoke" in c.areas


def test_report_numbers_and_ranking(exports):
    r = build_report(exports, cfg(), TODAY)
    rev, gold = r.areas
    assert rev.window_cm == 15 and rev.window_low_cm == 7.5 and rev.window_high_cm == 30
    assert gold.window_cm == 1  # the day-5 storm is outside the 3-day window
    assert [a.id for a in r.ranked] == ["revelstoke", "golden"]
    assert rev.spots[0].name == "Joss Mountain" and rev.spots[0].window_cm == 17
    assert rev.best_day == date(2026, 12, 2) and rev.agreement == "high"
    assert rev.confidence == "high"        # no AI rating: falls back to model agreement
    assert gold.confidence == "medium"     # no AI file: blend's daily agreement
    assert len(rev.days) == 5 and gold.days[4].snow_cm == 20


def test_avalanche_text_kept_out_unless_enabled(exports):
    off = build_report(exports, cfg(), TODAY).areas[0]
    assert "valanche" not in off.headline and off.headline  # fell back to a numbers headline
    on = build_report(exports, cfg(show_avalanche_ratings=True), TODAY).areas[0]
    assert on.headline.startswith("Avalanche danger")
    assert clean_text("Danger is High today", False) == ""
    assert clean_text("Fresh coat 🏔️ today", False) == "Fresh coat today"


def test_caption(exports):
    r = build_report(exports, cfg(), TODAY)
    text = build_caption(r)
    assert text.startswith("❄️ " + caption_marker(r) + "\n⚠️ Check avalanche.ca.\n")
    assert "REVELSTOKE: 15 cm (6 in) (models 8–30 cm, 3–12 in)" in text
    assert "Best day: Wed · -8 to -3°C" in text
    assert "Spots: Joss Mountain 17" in text
    assert "Freezing level 1,000–1,200 m (3,300–3,900 ft)" in text
    assert "Revy is getting a fresh coat 🏔️" in text
    assert "#DeepLineThrottle #sledding" in text
    assert len(text) <= 2200
    r.cfg.hashtags = [f"tag{i}" for i in range(8)]
    assert build_caption(r).split("\n")[-1] == "#tag0 #tag1 #tag2 #tag3 #tag4"  # Instagram's limit of 5


def test_story_and_reel_render(exports, tmp_path):
    r = build_report(exports, cfg(show_avalanche_ratings=True), TODAY)
    story = render_story(r, tmp_path / "story.png")
    from PIL import Image
    assert Image.open(story).size == (W, H)
    pytest.importorskip("imageio_ffmpeg")
    reel = render_reel(r, tmp_path / "reel.mp4", fps=4)
    assert reel.stat().st_size > 10_000


def test_caption_drops_detail_to_fit(exports):
    r = build_report(exports, cfg(), TODAY)
    full = build_caption(r)
    short = build_caption(r, budget=len(full) - 10)
    assert len(short) <= len(full) - 10
    assert "°C" not in short and short.startswith("❄️ ")
    assert "Freezing level" in short  # dropped only after temperatures
    shorter = build_caption(r, budget=len(short) - 30)
    assert "Freezing level" not in shorter


def test_post_refuses_wrong_account(monkeypatch, capsys):
    from snowforecast.social import __main__ as cli
    from snowforecast.social import instagram
    from snowforecast.timeutil import local_today

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"date": local_today("America/Edmonton").isoformat(), "rendered_at": "x", "reel": "reel.mp4",
                    "marker": "m", "caption": "c", "cover": "cover.jpg", "story": "story.png"}

    monkeypatch.setattr(cli.requests, "get", lambda *a, **k: Resp())
    monkeypatch.setenv("IG_USER_ID", "1")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "t")
    monkeypatch.setattr(instagram.Instagram, "username", lambda self: "turbo_todd")
    posted = []
    monkeypatch.setattr(instagram.Instagram, "post_reel", lambda self, *a: posted.append(("reel",) + a))
    monkeypatch.setattr(instagram.Instagram, "post_story", lambda self, *a: posted.append(("story",) + a))
    assert cli.main(["post", "--site", "https://example.org"]) == 1
    assert not posted
    assert "not @deeplinethrottle" in capsys.readouterr().out

    # Right account: the default is Stories only, so no Reel goes to the grid.
    monkeypatch.setattr(instagram.Instagram, "username", lambda self: "deeplinethrottle")
    monkeypatch.setattr(instagram.Instagram, "already_posted", lambda self, m: False)
    assert cli.main(["post", "--site", "https://example.org"]) == 0
    assert [p[0] for p in posted] == ["story"]
    assert posted[0][1].startswith("https://example.org/social/story.png")


def test_render_is_story_only_by_default(exports, tmp_path):
    from snowforecast.social.__main__ import main
    out = tmp_path / "social"
    assert main(["render", "--exports", str(exports), "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["index.html", "latest.json", "story.png"]
    page = (out / "index.html").read_text()
    assert "story.png?v=" in page and "reel.mp4" not in page and "Caption" not in page
    assert json.loads((out / "latest.json").read_text())["reel"] is None
