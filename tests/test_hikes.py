"""Tests for the Hikes page: joining recordings into hikes, repeats, numbers and the web routes."""
import math
import time
from datetime import datetime, timezone

import numpy as np
import pytest

from healthposters import hikes as H
from healthposters.model import HealthData, Track

T0 = datetime(2024, 6, 1, 8, 0, tzinfo=timezone.utc).timestamp()


def _walk(la, lo, t0, n=200, dla=0.0, dlo=0.0003, climb=300.0, kind="hiking", base=500.0):
    """A straight walk of n points, 20 s apart, from (la, lo), climbing ``climb`` metres."""
    i = np.arange(n)
    lat = la + i * dla; lon = lo + i * dlo
    ele = base + climb * i / (n - 1)
    return Track(id=f"t{t0}", start=datetime.fromtimestamp(t0, timezone.utc), kind=kind, lat=lat, lon=lon,
                 ele=ele, t=t0 + i * 20.0, hr=np.full(n, 120.0))


def _end(tr):
    return float(tr.lat[-1]), float(tr.lon[-1]), float(tr.t[-1])


def _hikes(tracks):
    d = HealthData("apple"); d.tracks = tracks
    return H.build(d)


def test_accidental_split_is_joined():
    a = _walk(46.0, 7.0, T0)
    la, lo, t = _end(a)
    b = _walk(la, lo + 0.0005, t + 600)                 # 10 minutes later, ~40 m on
    hs = _hikes([a, b])
    assert len(hs) == 1 and hs[0]["days"] == 1 and len(hs[0]["recs"]) == 2


def test_trek_days_are_joined():
    legs, t = [], T0
    la, lo = 28.0, 84.0
    for _ in range(3):
        leg = _walk(la, lo, t, base=500 + 300 * len(legs))
        legs.append(leg)
        la, lo, end = _end(leg)
        t = end + 14 * 3600                              # sleep, start next morning where we stopped
    hs = _hikes(legs)
    assert len(hs) == 1
    h = hs[0]
    assert h["days"] == 3 and h["default_name"] == "Gandaki Zone, Nepal"    # no route here: the place
    assert h["up"] == pytest.approx(900, rel=0.1)       # three 300 m climbs
    assert H.detail(h, {})["camps"] == ["Night 1", "Night 2"]


def test_day_loops_from_one_hotel_stay_apart():
    def loop(t0):
        out = _walk(46.0, 7.0, t0, n=100)
        back = _walk(float(out.lat[-1]), float(out.lon[-1]), t0 + 2000, n=100, dlo=-0.0003, climb=-300)
        tr = Track(id=f"l{t0}", start=out.start, kind="hiking", lat=np.r_[out.lat, back.lat], lon=np.r_[out.lon, back.lon],
                   ele=np.r_[out.ele, back.ele + 300], t=np.r_[out.t, back.t], hr=np.r_[out.hr, back.hr])
        return tr
    hs = _hikes([loop(T0), loop(T0 + 86400), loop(T0 + 2 * 86400)])
    assert len(hs) == 3 and all(h["days"] == 1 for h in hs)
    # same start, finish and length: one route walked three times
    assert {h["repeats"] for h in hs} == {3} and len({h["route"] for h in hs}) == 1


def _join(*trs):
    """One recording made of several walks (a workout paused and resumed)."""
    c = lambda f: np.concatenate([getattr(t, f) for t in trs])
    return Track(id="j", start=trs[0].start, kind="hiking", lat=c("lat"), lon=c("lon"), ele=c("ele"), t=c("t"), hr=c("hr"))


def test_one_recording_paused_overnight_is_two_days():
    a = _walk(28.0, 84.0, T0)                                   # 08:00 UTC
    la, lo, t = _end(a)
    b = _walk(la, lo, t + 15 * 3600, base=800)                  # resumed the next morning
    la, lo, t = _end(b)
    c = _walk(la, lo, t + 2.5 * 3600, base=1100)                # a long lunch: still day two
    h = _hikes([_join(a, b, c)])[0]
    assert h["days"] == 2 and len(h["recs"]) == 1
    assert H.detail(h, {})["camps"] == ["Night 1"]
    assert h["dayidx"][0][1] == len(a.lat) - 1                 # the night is where it was paused


def test_trek_goes_on_after_a_transfer():
    a = _walk(28.0, 84.0, T0)
    la, lo, t = _end(a)
    b = _walk(la + 0.15, lo + 0.1, t + 14 * 3600, base=1500)    # a jeep, ~19 km, then walk on
    la, lo, t = _end(b)
    c = _walk(la, lo, t + 14 * 3600, base=1800)
    hs = _hikes([a, b, c])
    assert len(hs) == 1 and hs[0]["days"] == 3
    h = hs[0]
    assert [r["transfer"] for r in h["recs"]] == [False, True, False]
    assert h["up"] == pytest.approx(900, rel=0.1)              # the ride's change of height isn't climbing
    km = 199 * 0.0003 * 111.32 * np.cos(np.radians(28))
    assert h["dist"] == pytest.approx(3 * km, rel=0.05)         # nor is its distance walked
    d = H.detail(h, {})
    assert len(d["transfers"]) == 1 and d["transfers"][0]["km"] > 15
    # a loop the next day, 20 km away, is a day hike, not a trek
    loop_day = _walk(la + 0.15, lo, t + 14 * 3600, n=100)
    back = _walk(float(loop_day.lat[-1]), float(loop_day.lon[-1]), float(loop_day.t[-1]) + 20, n=100, dlo=-0.0003, climb=-300)
    assert len(_hikes([a, _join(loop_day, back)])) == 2
    # a road trip of one-way day hikes (a ride before each, no night walked on from) stays apart
    assert len(_hikes([a, b])) == 2


@pytest.mark.parametrize("glitch_at", [0.0, 150.0])   # reads 0, or a wrong height
def test_elevation_glitches_are_smoothed_over(glitch_at):
    up = _walk(46.0, 7.0, T0, n=300, climb=600)
    la, lo, t = _end(up)
    # paused at the top, and on resuming the altitude reads 0 for a while before it recovers
    glitch = _walk(la, lo, t + 1800, n=30, dlo=0.00001, climb=0, base=glitch_at)
    down = _walk(la, lo + 0.0003, t + 2400, n=300, climb=-600, base=1100)
    h = _hikes([_join(up, glitch, down)])[0]
    assert h["up"] == pytest.approx(600, rel=0.1) and h["down"] == pytest.approx(600, rel=0.1)
    assert h["es"].min() > 450
    # a step that stays (the altimeter reset on resuming) is lined up, not climbed
    a = _walk(46.0, 7.0, T0, n=300, climb=300)
    la, lo, t = _end(a)
    b = _walk(la, lo, t + 900, n=100, climb=50, base=800 - 200)
    h = _hikes([_join(a, b)])[0]
    assert h["up"] == pytest.approx(350, rel=0.1) and h["down"] < 30


def test_noise_and_standing_still_are_not_climbing():
    rng = np.random.default_rng(3)
    n = 4 * 3600                                    # four hours, a point a second
    v = np.full(n, 1.2)
    for s0 in (2000, 6000, 9000):
        v[s0:s0 + 900] = 0                          # 15-minute stops
    km = np.cumsum(v) / 1000
    true = 800 + 600 * np.sin(np.pi * km / km[-1])
    drift = np.zeros(n); a = np.exp(-1 / 40)
    for i in range(1, n):                            # altitude error that wanders for tens of seconds
        drift[i] = a * drift[i - 1] + rng.normal(0, 4 * np.sqrt(1 - a * a))
    lat = 46.0 + km / 110.57
    tr = Track(id="n", start=datetime.fromtimestamp(T0, timezone.utc), kind="hiking", lat=lat, lon=np.full(n, 7.0),
               ele=true + drift + rng.normal(0, 1, n), t=T0 + np.arange(n, dtype=float), hr=np.full(n, 110.0))
    h = _hikes([tr])[0]
    assert h["up"] == pytest.approx(600, rel=0.15) and h["down"] == pytest.approx(600, rel=0.15)
    assert h["top"] == pytest.approx(1400, abs=10)


def test_watch_climb_is_used_when_saved():
    a = _walk(46.0, 7.0, T0, climb=300)
    la, lo, t = _end(a)
    b = _walk(la, lo, t + 15 * 3600, climb=-200, base=800)
    a.device_climb_m = 360.0                          # the barometer saw more than GPS altitude
    h = _hikes([a, b])[0]
    assert h["climb_from"] == "mixed"
    assert h["up"] == pytest.approx(360, abs=2)       # day 1 from the watch, day 2 had no climb
    assert h["down"] == pytest.approx(200, rel=0.1)    # day 1 only climbed: no descent to scale
    d = H.detail(h, {})
    assert d["pts"][-1][7] == pytest.approx(h["up"], abs=1)
    b.device_climb_m = 5.0
    a.__dict__.pop("_hikes", None)
    assert _hikes([a, b])[0]["climb_from"] == "watch"


def test_paused_stretch_is_marked():
    a = _walk(46.0, 7.0, T0)
    la, lo, t = _end(a)
    b = _walk(la, lo + 0.006, t + 400)              # ~460 m on with no points between
    h = _hikes([_join(a, b)])[0]
    assert h["gaps"] == [len(a.lat)]
    d = H.detail(h, {})
    assert len(d["gaps"]) == 1 and d["pts"][d["gaps"][0]][0] - d["pts"][d["gaps"][0] - 1][0] > .4


def _trek_days(n, la=28.0, lo=84.0, t=T0):
    days = []
    for k in range(n):
        leg = _walk(la, lo, t, base=500 + 300 * k)
        days.append(leg)
        la, lo, t = _end(leg)
        t += 14 * 3600
    return days, (la, lo, t)


def test_trek_under_way_goes_on_after_long_ride_and_side_trip():
    days, (la, lo, t) = _trek_days(3)
    far_ride = _walk(la + 0.8, lo + 0.5, t)          # a ~100 km bus ride
    la2, lo2, t2 = _end(far_ride)
    out = _walk(la2 + 0.1, lo2, t2 + 14 * 3600, n=100)   # another ride, to a side trip out and back
    back = _walk(float(out.lat[-1]), float(out.lon[-1]), float(out.t[-1]) + 20, n=100, dlo=-0.0003, climb=-300)
    side = _join(out, back)
    last = _walk(float(side.lat[-1]), float(side.lon[-1]) + 0.0001, float(side.t[-1]) + 14 * 3600)
    hs = _hikes(days + [far_ride, side, last])
    assert len(hs) == 1 and hs[0]["days"] == 6
    assert len(_hikes(days + [far_ride, side])) == 1         # a loop the morning after a ride: the trek goes on
    late = _join(*[_walk(float(x.lat[0]), float(x.lon[0]), float(x.t[0]) + 20 * 3600, n=100, dlo=dl, climb=c)
                   for x, dl, c in ((out, 0.0003, 300), (back, -0.0003, -300))])
    assert len(_hikes(days + [far_ride, late])) == 2         # after a rest day, a loop with nothing after it: a day hike
    # without a night walked on from where it slept, a long ride doesn't join two day hikes
    assert len(_hikes([days[0], far_ride])) == 2


def test_join_and_split_by_hand():
    a = _walk(46.0, 7.0, T0)
    b = _walk(46.5, 7.5, T0 + 86400)
    d = HealthData("apple"); d.tracks = [a, b]
    assert len(H.build(d)) == 2
    hs = H.build(d, {H.rec_id(b): "join"})
    assert len(hs) == 1 and hs[0]["recs"][1]["transfer"] and hs[0]["days"] == 2
    days, _ = _trek_days(3)
    d.tracks = days
    hs = H.build(d, {H.rec_id(days[2]): "split"})
    assert [h["days"] for h in hs] == [1, 2]


def test_far_apart_hikes_and_other_kinds_are_separate():
    a = _walk(46.0, 7.0, T0)
    b = _walk(46.5, 7.5, T0 + 4 * 3600)                  # same day, far away
    run = _walk(46.0, 7.0, T0 + 9 * 3600, kind="running")
    no_times = _walk(46.0, 7.0, T0 + 86400); no_times.t = None
    hs = _hikes([a, b, run, no_times])
    assert len(hs) == 2 and {h["repeats"] for h in hs} == {1}


def test_numbers():
    h = _hikes([_walk(46.0, 7.0, T0, n=300)])[0]
    km = 299 * 0.0003 * 111.32 * np.cos(np.radians(46))
    assert h["dist"] == pytest.approx(km, rel=0.03)
    assert h["mv"] == pytest.approx(299 * 20, rel=0.02)
    assert h["up"] == pytest.approx(300, rel=0.1) and h["down"] < 20
    assert h["hrAvg"] == pytest.approx(120)
    assert h["vam"] > 0 and h["aUp"] > 0
    d = H.detail(h, {"x": "y"})
    assert len(d["pts"]) <= 5000 and len(d["pts"][0]) == 9
    assert d["pts"][-1][7] == pytest.approx(h["up"], abs=1)       # running climb, for splits and days
    s = H.summary(h, {h["route"]: "My hill"})
    assert s["name"] == "My hill" and len(s["glyph"]) > 10


def test_loaders_keep_times(tmp_path):
    from healthposters.loaders import load

    from .fixtures import apple_zip
    data = load(apple_zip(str(tmp_path / "export.zip")))
    timed = [t for t in data.tracks if t.t is not None]
    assert timed and all(np.all(np.diff(t.t) >= 0) for t in timed)
    assert H.build(data)                                 # the fixture's hikes come through


# ---------------------------------------------------------------- web
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTHPOSTERS_HOME", str(tmp_path))
    import importlib

    import healthposters.web.app as webapp
    importlib.reload(webapp)
    return webapp.create_app().test_client()


def test_hikes_pages(client):
    r = client.post("/jobs", data={"sample": "1", "person": "Alex", "units": "imperial", "home": "US"}, content_type="multipart/form-data")
    jid = r.headers["Location"].rstrip("/").split("/")[-1]
    for _ in range(400):
        if client.get(f"/jobs/{jid}/status").get_json()["status"] in ("ready", "error"):
            break
        time.sleep(0.25)
    assert b"Your hikes" in client.get(f"/jobs/{jid}").data
    page = client.get(f"/jobs/{jid}/hikes")
    assert page.status_code == 200 and b"hikes.js" in page.data
    assert client.get("/assets/hikes.js").status_code == 200 and client.get("/assets/hikes.css").status_code == 200
    assert client.get(f"/jobs/{jid}/api/hikes/progress").get_json()["stage"] == "open"     # nothing read yet
    j = client.get(f"/jobs/{jid}/api/hikes").get_json()
    assert j["units"] == "imperial" and len(j["hikes"]) > 20
    p = client.get(f"/jobs/{jid}/api/hikes/progress").get_json()      # the page's loader hears how far it got
    assert p["stage"] == "done" and p["done"] == p["total"] == len(j["hikes"])
    trek = next(h for h in j["hikes"] if h["days"] == 5)
    assert trek["name"].endswith(", Nepal") and trek["date"] == "2024-01-08"
    assert trek["place"]["country"] == "Nepal"
    assert max(h["repeats"] for h in j["hikes"]) >= 10            # the loop near home
    d = client.get(f"/jobs/{jid}/api/hikes/{trek['id']}").get_json()
    assert len(d["recs"]) == 5 and [r["transfer"] for r in d["recs"]] == [False, False, False, True, False] and len(d["transfers"]) == 1 and d["camps"] == ["Night 1", "Night 2", "Night 3", "Night 4"]
    assert client.get(f"/jobs/{jid}/api/hikes/nope").status_code == 404
    # rename, then clear the name
    assert client.post(f"/jobs/{jid}/api/hikes/{trek['id']}/name", json={"name": "Annapurna"}).status_code == 200
    names = {h["id"]: h["name"] for h in client.get(f"/jobs/{jid}/api/hikes").get_json()["hikes"]}
    assert names[trek["id"]] == "Annapurna"
    client.post(f"/jobs/{jid}/api/hikes/{trek['id']}/name", json={"name": ""})
    names = {h["id"]: h["name"] for h in client.get(f"/jobs/{jid}/api/hikes").get_json()["hikes"]}
    assert names[trek["id"]] == trek["name"]


def _out_back(lo_step, la_step, km, t0):
    """Out along a straight trail and back to the trailhead."""
    n = max(20, int(km / 2 / (math.hypot(lo_step * 111.32 * .69, la_step * 110.57)) ))
    out = _walk(46.0, 7.0, t0, n=n, dla=la_step, dlo=lo_step)
    back = _walk(float(out.lat[-1]), float(out.lon[-1]), float(out.t[-1]) + 20, n=n, dla=-la_step, dlo=-lo_step, climb=-300)
    return _join(out, back)


def test_same_hike_further_one_time_but_not_other_trails():
    day = 86400
    short = _out_back(0.0003, 0.0, 8, T0)                    # east, turned back early
    long_ = _out_back(0.0003, 0.0, 12, T0 + 30 * day)        # east, went further
    other = _out_back(0.0, 0.0003, 9, T0 + 60 * day)         # north from the same trailhead
    hs = _hikes([short, long_, other])
    by = {h["id"]: h for h in hs}
    s, l, o = (by[H.rec_id(t)] for t in (short, long_, other))
    assert s["route"] == l["route"] and s["repeats"] == 2
    assert o["route"] != s["route"] and o["repeats"] == 1
    # a short stroll along a shared approach joins one of them, and never chains two trails
    stroll = _out_back(0.0003, 0.0, 7, T0 + 90 * day)
    hs = _hikes([short, long_, other, stroll])
    assert len({h["route"] for h in hs}) == 2
