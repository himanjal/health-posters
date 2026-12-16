"""Tests for the richer data model, metrics, the new posters and the Explore dashboard."""
import json
import pickle
import time

import numpy as np
import pandas as pd
import pytest

from healthposters import metrics as M
from healthposters.loaders import load
from healthposters.model import HealthData, workout_kind
from healthposters.posters import REGISTRY, Options, catalogue, generate, render_one

from .fixtures import apple_zip, garmin_zip

NEW = ["fitness", "nights", "week_clock", "tree_rings", "sleep_stages", "workouts", "rings", "records", "relations"]


@pytest.fixture(scope="module")
def apple(tmp_path_factory):
    return load(apple_zip(str(tmp_path_factory.mktemp("a") / "export.zip")))


@pytest.fixture(scope="module")
def demo_path(tmp_path_factory):
    from healthposters.demo import make_demo
    return make_demo(str(tmp_path_factory.mktemp("d") / "sample.zip"))


@pytest.fixture(scope="module")
def demo(demo_path):
    return load(demo_path).with_places("US")


# ---------------------------------------------------------------- loaders
def test_apple_new_tables(apple):
    W = apple.workouts
    assert set(W.kind) == {"hiking", "running", "strength"}
    run = W[W.kind == "running"].iloc[0]
    assert run.duration_min == 30 and run.kcal == 270 and run.distance_km == pytest.approx(3.1 * 1.609344, rel=1e-3)
    assert run.avg_hr > 100
    st = apple.nights.dropna(subset=["deep_h"])
    assert len(st) > 100 and st.loc[st.index >= "2024-08-01", "deep_h"].median() == pytest.approx(1.0)
    assert set(apple.sleep_segments.stage) >= {"deep", "core", "rem", "awake"}
    # staged nights don't keep a plain "in bed" span
    staged = set(apple.sleep_segments.loc[apple.sleep_segments.stage == "deep", "night"])
    assert not ((apple.sleep_segments.night.isin(staged)) & (apple.sleep_segments.stage == "inbed")).any()
    assert len(apple.rings) == 500 and set(apple.rings.columns) >= {"move_kcal", "move_goal", "stand_h"}
    assert apple.profile["dob"] == "1990-05-04"
    assert apple.steps_hourly.shape[1] == 24
    # hourly steps add up to the daily total (the larger of watch and phone each hour)
    day = apple.steps_hourly.sum(axis=1)
    assert day.sum() == pytest.approx(apple.daily.steps.sum(), rel=0.15)
    assert 94 <= apple.daily.spo2.median() <= 99          # stored as a fraction, shown as %
    assert apple.daily.exercise_min.notna().sum() == 500


def test_garmin_workouts_and_stages(tmp_path):
    d = load(garmin_zip(str(tmp_path / "g.zip")))
    assert len(d.workouts) > 40 and (d.workouts.kind == "hiking").all() and d.workouts.duration_min.notna().all()
    assert d.nights.deep_h.median() == pytest.approx(5000 / 3600)


def test_workout_kinds():
    assert workout_kind("Traditional Strength Training") == "strength"
    assert workout_kind("High Intensity Interval Training") == "cardio"
    assert workout_kind("trail_running") == "running"
    assert workout_kind("Yoga") == "mind & body"
    assert workout_kind("Tennis") == "sports"
    assert workout_kind("Underwater Basket Weaving") == "other"


def test_daily_plus_lines_up_sleep_with_the_morning(apple):
    D = apple.daily_plus()
    night = apple.nights.index[10]
    assert D.loc[night + pd.Timedelta(days=1), "sleep_h"] == apple.nights.loc[night, "asleep_h"]
    assert 5 < D.waketime_h.median() < 8


# ---------------------------------------------------------------- filters
def test_filter(apple):
    f = apple.filter("2024-03-01", "2024-03-31")
    assert f.daily.index.min() >= pd.Timestamp("2024-03-01") and f.daily.index.max() <= pd.Timestamp("2024-03-31")
    assert all(t.date.month == 3 for t in f.tracks) and (f.workouts.date.dt.month == 3).all()
    we = apple.filter(days="weekends")
    assert set(we.daily.index.weekday) == {5, 6} and set(we.nights.index.weekday) <= {5, 6}
    it = apple.filter(countries=["it"])
    assert set(it.places.country) == {"IT"} and len(it.daily) == (apple.country_by_day() == "IT").sum()
    # filtering never changes the source
    assert len(apple.daily) == 500
    # pickles don't carry caches, filtered or not
    assert not any(k.startswith("_") for k in pickle.loads(pickle.dumps(it)).__dict__)


def test_old_pickles_get_new_fields():
    d = HealthData(source="apple")
    for k in ("workouts", "steps_hourly", "sleep_segments", "rings", "profile", "scope"):
        del d.__dict__[k]
    d2 = pickle.loads(pickle.dumps(d))
    assert d2.workouts.empty and d2.profile == {} and generate(d2) == []


# ---------------------------------------------------------------- metrics
def test_fitness_score(demo):
    F = M.fitness_score(demo)
    s = F.score.dropna()
    assert len(s) > 1000 and s.between(0, 100).all()
    # the made-up person starts running in March 2023: fitter afterwards
    assert s["2025-01":"2025-06"].mean() > s["2022-01":"2022-12"].mean() + 25
    # and drops during the injury in mid-2024
    assert s["2024-06-15":"2024-07-05"].mean() < s["2024-04-01":"2024-05-15"].mean()
    # weights: zeroing every part but one makes the score that part
    only = {k: 0 for k, *_ in M.FITNESS}; only["rhr"] = 10
    F2 = M.fitness_score(demo, only)
    both = F2[["score", "rhr"]].dropna()
    assert np.allclose(both.score, both.rhr)
    # a filtered copy is scored against the whole history, not re-ranked
    f = demo.filter("2025-01-01", "2025-03-31")
    Ff = M.fitness_score(f)
    assert np.allclose(Ff.score.dropna(), F.score.loc[Ff.score.dropna().index])


def test_records(demo):
    recs = {r["label"]: r for r in M.records(demo, Options(units="metric"))}
    assert {"Biggest day", "Longest 10,000-step streak", "Peak VO2 max", "Longest night", "Highest point", "Longest workout"} <= set(recs)
    assert recs["Highest point"]["value"].endswith(" m") and recs["Biggest day"]["day"]


def test_relations(apple):
    R = M.relations(apple, mode="raw")
    r = R[(R.x == "steps") & (R.y == "distance_km")]
    assert len(r) == 0 or bool(r.same.iat[0])
    assert R.r.between(-1, 1).all() and (R.n >= 30).all()
    assert M.same_thing("sleep_h", "waketime_h") and not M.same_thing("steps", "sleep_h")
    assert M.spearman(pd.Series([1, 2, 3, 4]), pd.Series([10, 20, 30, 45])) == pytest.approx(1)
    assert M.spearman(pd.Series([1, 2, 3, 4]), pd.Series([4, 3, 2, 1])) == pytest.approx(-1)
    P, B = M.pair(apple, "steps", "rhr", lag=1)
    assert len(P) > 300 and len(B) >= 2


def test_clock_and_fmt():
    assert M.clock(23.5) == "11:30pm" and M.clock(30.25) == "6:15am" and M.clock(12) == "12:00pm"
    assert M.fmt("distance_km", 10, Options(units="imperial")) == "6.2 mi"
    assert M.fmt("steps", 1234.4) == "1,234"


# ---------------------------------------------------------------- posters
def test_new_posters_available_and_render(apple):
    d = apple.with_places("US")
    cat = {c["id"]: c for c in catalogue(d)}
    for pid in NEW:
        assert cat[pid]["available"], (pid, cat[pid]["reason"])
        pages = render_one(d, Options(person="Test", interactive=True), pid)
        assert pages and all(h.startswith('<div class="poster"') for _, h in pages)


def test_every_setting_renders(demo):
    """Every option of every select setting draws without error."""
    for pid, cls in REGISTRY.items():
        if not cls.available(demo)[0]:
            continue
        for spec in cls.params(demo):
            values = [o[0] for o in spec["options"]] if spec["type"] == "select" else (
                [spec["min"], spec["max"]] if spec["type"] == "range" else ["1", "0"])
            for v in values:
                pages = cls.render(demo, Options(params={pid: {spec["key"]: v}}))
                assert pages, (pid, spec["key"], v)


def test_settings_are_validated(demo):
    cls = REGISTRY["tree_rings"]
    assert cls.p(demo, Options(params={"tree_rings": {"metric": "not-a-metric"}}), "metric") == "steps"
    assert cls.p(demo, Options(params={"tree_rings": {"metric": "rhr"}}), "metric") == "rhr"
    f = REGISTRY["fitness"]
    assert f.p(demo, Options(params={"fitness": {"w_vo2": "900"}}), "w_vo2") == 50
    assert f.p(demo, Options(params={"fitness": {"w_vo2": "abc"}}), "w_vo2") == 25
    assert f.p(demo, Options(params={"fitness": {"braid": "0"}}), "braid") is False


def test_interactive_targets(demo):
    html = render_one(demo, Options(interactive=True), "steps_barcode")[0][1]
    assert html.count("data-day=") > 1000
    assert "data-filter=\"country=" in render_one(demo, Options(), "steps_by_country")[0][1]
    assert "data-param=\"x=" in render_one(demo, Options(), "relations")[0][1]
    # print versions don't carry the per-day hover layer
    assert render_one(demo, Options(interactive=False), "steps_barcode")[0][1].count("data-day=") < 10


def test_scope_in_kicker(demo):
    html = render_one(demo.filter("2024-01-01", "2024-12-31"), Options(scope="2024 · USA"), "fitness")[0][1]
    assert "2024 · USA" in html


def test_demo_makes_every_poster(demo):
    missing = [c["id"] for c in catalogue(demo) if not c["available"]]
    assert missing == [], missing


# ---------------------------------------------------------------- web
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTHPOSTERS_HOME", str(tmp_path))
    import importlib
    import healthposters.web.app as webapp
    importlib.reload(webapp)
    return webapp.create_app().test_client()


def _wait(c, jid):
    for _ in range(240):
        s = c.get(f"/jobs/{jid}/status").get_json()
        if s["status"] in ("ready", "error"):
            return s
        time.sleep(0.25)
    return s


def test_explore_api(client):
    r = client.post("/jobs", data={"sample": "1", "person": "Alex", "units": "metric", "home": "US"}, content_type="multipart/form-data")
    jid = r.headers["Location"].rstrip("/").split("/")[-1]
    assert _wait(client, jid)["status"] == "ready"
    assert b"Open the dashboard" in client.get(f"/jobs/{jid}").data
    page = client.get(f"/jobs/{jid}/explore")
    assert page.status_code == 200 and b"explore.js" in page.data
    assert client.get("/static/explore.js").status_code == 200
    meta = client.get(f"/jobs/{jid}/api/meta").get_json()
    assert {v["id"] for v in meta["views"] if v["available"]} >= set(NEW)
    assert meta["years"] == [2022, 2023, 2024, 2025] and meta["overview"]["key"] == "steps"
    assert any(c["code"] == "IT" for c in meta["countries"])
    fit = next(v for v in meta["views"] if v["id"] == "fitness")
    assert any(p["key"] == "w_vo2" for p in fit["params"])
    # a filtered view, with a setting
    j = client.get(f"/jobs/{jid}/api/view/tree_rings?start=2024-01-01&end=2024-12-31&days=weekends&p.metric=rhr").get_json()
    assert j["available"] and j["scope"] == "2024 · weekends" and "Resting heart rate" in j["pages"][0]["html"]
    assert next(p for p in j["params"] if p["key"] == "metric")["value"] == "rhr"
    # too little data says why instead of failing
    j = client.get(f"/jobs/{jid}/api/view/wrapped?countries=NP").get_json()
    assert j["available"] is False and j["reason"]
    assert client.get(f"/jobs/{jid}/api/view/nope").status_code == 404
    assert client.get(f"/jobs/{jid}/api/view/calendar?start=garbage").status_code == 400
    # one day
    day = client.get(f"/jobs/{jid}/api/day/2024-01-12").get_json()
    assert day["place"]["code"] == "NP" and day["night"]["segments"] and day["metrics"] and day["prev"] == "2024-01-11"
    assert len(day["hourly_steps"]) == 24 and len(day["heart"]) == 48
    hike = next(d for d in pd.date_range("2022-06-18", "2022-07-02") if client.get(f"/jobs/{jid}/api/day/{d:%Y-%m-%d}").get_json()["routes"])
    assert hike is not None
    # print version of the filtered view (HTML needs no browser)
    r = client.get(f"/jobs/{jid}/api/export/fitness.html?start=2024-01-01&end=2024-12-31")
    assert r.status_code == 200 and b"The fitness line" in r.data and b"2024" in r.data
    assert "fitness-line-2024.html" in r.headers["Content-Disposition"]
    # changing options rebuilds and the dashboard follows
    client.post(f"/jobs/{jid}/options", data={"person": "Sam", "units": "imperial", "home": "US"})
    assert "Sam" in client.get(f"/jobs/{jid}/api/view/records").get_json()["pages"][0]["html"]
    assert client.post(f"/jobs/{jid}/delete").status_code == 302


def test_cli_demo(tmp_path):
    from healthposters.cli import main
    main(["demo", str(tmp_path / "s.zip")])
    assert (tmp_path / "s.zip").stat().st_size > 1_000_000


def test_workout_stars_never_sit_on_top_of_each_other(apple):
    import re
    from healthposters.posters.activity import pack
    # the packer: every circle keeps clear of the others, close to where it belongs
    rng = np.random.default_rng(1)
    items = [(300 + rng.normal(0, 5), 200 + rng.normal(0, 3), 4.0) for _ in range(40)]
    pos, failed = pack(items, 0, 736)
    P = np.array(pos)
    d = np.hypot(P[:, None, 0] - P[None, :, 0], P[:, None, 1] - P[None, :, 1]) + np.eye(len(P)) * 99
    assert failed == 0 and d.min() >= 8 and np.abs(P[:, 1] - 200).max() <= 12 + 10
    # the poster: stars overlap at most by about a third of their width
    html = Workouts_render(apple)
    stars = [(float(a), float(b), float(c)) for a, b, c in re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)"', html)]
    assert len(stars) == len(apple.workouts)
    S = np.array(stars)
    gap = np.hypot(S[:, None, 0] - S[None, :, 0], S[:, None, 1] - S[None, :, 1]) - 0.62 * (S[:, None, 2] + S[None, :, 2]) + np.eye(len(S)) * 99
    assert gap.min() > -0.2


def Workouts_render(data):
    from healthposters.posters import Options
    from healthposters.posters.activity import Workouts
    return Workouts.render(data, Options(interactive=False))[0][1]


def test_poster_order_and_fitness_trend(apple):
    from healthposters.posters import ordered
    ids = [pid for pid, _ in ordered()]
    assert ids[:10] == ["steps_by_country", "day_by_country", "steps_barcode", "travel_arcs", "sleep_by_country",
                        "sleep_stages", "workouts", "fitness", "walking", "heart_clock"]
    assert ids[-1] == "wrapped"
    slugs = [s for s, _ in generate(apple, Options())]
    assert slugs.index("steps-by-country") < slugs.index("fitness-line") and slugs[-1].startswith("wrapped")
    cat = [c["id"] for c in catalogue(apple)]
    assert cat == ids
    on = render_one(apple, Options(), "fitness")[0][1]
    off = render_one(apple, Options(params={"fitness": {"trend": "0"}}), "fitness")[0][1]
    assert "3-month trend" in on and "Heading" in on and "stroke-dasharray=\"6 3\"" in on
    assert "3-month trend" not in off and "Heading" not in off


def test_dates_portable_to_windows():
    # strftime's %-d / %-I crash on Windows: dates go through healthposters.dates.when instead
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parent.parent / "healthposters"
    bad = [f"{p.name}:{i}" for p in root.rglob("*.py") if p.name != "dates.py"
           for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
           if re.search(r"%-[a-zA-Z]", line) and "when(" not in line]
    assert not bad, bad
    from healthposters.dates import when
    assert when("2025-01-05 19:05", "%a %-d %b %Y, %-I:%M%p") == "Sun 5 Jan 2025, 7:05PM"


def test_dashboard_assets_served_as_package_resources(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTHPOSTERS_HOME", str(tmp_path))
    import importlib
    import healthposters.web.app as webapp
    importlib.reload(webapp)
    c = webapp.create_app().test_client()
    for name, kind in (("explore.js", "javascript"), ("explore.css", "css")):
        r = c.get(f"/assets/{name}")
        assert r.status_code == 200 and kind in r.headers["Content-Type"] and len(r.data) > 1000
    assert c.get("/assets/../app.py").status_code == 404 and c.get("/assets/nope.js").status_code == 404
