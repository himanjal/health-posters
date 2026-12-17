import os
import time

import pandas as pd

import pytest

from healthposters.loaders import detect, load
from healthposters.posters import Options, catalogue, generate
from healthposters.render import playwright_ok, write

from .fixtures import apple_zip, garmin_zip


@pytest.fixture(scope="module")
def apple(tmp_path_factory):
    return apple_zip(str(tmp_path_factory.mktemp("a") / "export.zip"))


@pytest.fixture(scope="module")
def garmin(tmp_path_factory):
    return garmin_zip(str(tmp_path_factory.mktemp("g") / "garmin.zip"))


def test_detect(apple, garmin):
    assert detect(apple) == "apple"
    assert detect(garmin) == "garmin"


def test_apple_loader(apple):
    d = load(apple)
    assert len(d.daily) == 500
    # steps take the larger of watch/phone, never the sum
    assert d.daily.steps.max() <= 15000
    assert d.daily.distance_km.mean() > 1.5           # miles converted to km
    assert {"rhr", "hrv", "vo2", "flights"} <= set(d.daily.columns)
    assert len(d.nights) > 300 and d.nights.asleep_h.median() == pytest.approx(7, abs=0.01)
    assert set(d.places.country) == {"US", "IT", "IN"}
    # nights logged only as time in bed still count, and still place the day
    inbed = d.nights[d.nights["measure"] == "in bed"]
    assert len(inbed) == 14 and inbed.asleep_h.median() == pytest.approx(8, abs=0.01)
    assert (d.places.loc[inbed.index, "tz"] == "America/Chicago").all()
    assert len(d.tracks) == 8 and all(t.kind == "hiking" for t in d.tracks)
    assert d.hr_profile.shape[1] == 12 and len(d.hr_profile) >= 500   # one reading every 2 hours


def test_garmin_loader(garmin):
    d = load(garmin)
    assert len(d.daily) == 420
    assert d.daily.steps.min() >= 3000
    assert d.daily.vo2.notna().sum() == 14
    assert len(d.nights) > 400
    assert set(d.places.country) == {"US", "IT", "NP"}   # from activity coordinates


def test_bundled_borders():
    from healthposters.geo import latlon_countries
    # near borders and coasts, where nearest-city lookups go wrong
    pts = [(47.61, -122.33), (49.28, -123.12), (27.72, 85.32), (28.61, 77.21), (45.98, 7.66), (40.70, -74.02), (0.0, 0.0)]
    assert latlon_countries(pts) == ["US", "CA", "NP", "IN", "CH", "US", None]


def test_hand_added_places(garmin):
    d = load(garmin)
    d.places = d.places.iloc[0:0]
    # a home country plus a hand-added trip still gives a steps-by-country poster
    assert generate(d.with_places("US", [("2024-06-01", "2024-06-20", "IT")]), Options(), ["steps_by_country"])


@pytest.mark.parametrize("which", ["apple", "garmin"])
def test_all_core_posters(which, request):
    d = load(request.getfixturevalue(which))
    cat = {c["id"]: c for c in catalogue(d)}
    expected = {"calendar", "wrapped", "resting_hr", "steps_by_country", "chapters"}
    if which == "apple":
        expected |= {"light_paintings", "heart_clock", "travel_arcs"}
    expected |= {"day_by_country", "sleep_by_country", "steps_barcode", "fitness", "nights", "tree_rings", "sleep_stages", "workouts", "records", "relations"}
    if which == "apple":
        expected |= {"week_clock", "rings", "walking"}
    for pid in expected:
        assert cat[pid]["available"], (pid, cat[pid]["reason"])
    pages = generate(d, Options(person="Test"))
    slugs = [s for s, _ in pages]
    assert "calendar" in slugs and any(s.startswith("wrapped-") for s in slugs)
    for _, html in pages:
        assert html.startswith('<div class="poster"') and "nan" not in html.lower().split("<svg")[0]


def test_missing_data_is_skipped(tmp_path):
    from healthposters.model import HealthData
    d = HealthData(source="apple")
    assert generate(d) == []
    assert all(not c["available"] for c in catalogue(d))


def test_places_overrides(apple):
    d = load(apple).with_places("GB", [("2024-01-01", "2024-01-05", "fr")])
    c = d.country_by_day()
    assert c.loc["2024-01-03"] == "FR"
    # only one-day gaps at country changes (likely travel days) stay unknown
    assert c.isna().sum() <= 10


def test_home_fill_skips_short_foreign_gaps():
    import pandas as pd
    from healthposters.model import HealthData
    days = pd.date_range("2024-01-01", "2024-03-31")
    places = pd.DataFrame({"country": None, "tz": None, "how": "x"}, index=pd.DatetimeIndex([]))
    for d in list(pd.date_range("2024-01-10", "2024-01-20")):
        places.loc[d] = ["US", None, "x"]
    places.loc[pd.Timestamp("2024-02-01")] = ["IT", None, "x"]
    places.loc[pd.Timestamp("2024-02-06")] = ["FR", None, "x"]
    d = HealthData(source="apple", daily=pd.DataFrame({"steps": 5000.0}, index=days), places=places.sort_index())
    c = d.with_places("US").country_by_day()
    assert c["2024-01-03"] == "US"          # before first record
    assert c["2024-01-25"] == "US"          # gap next to a home day
    assert pd.isna(c["2024-02-03"])          # short gap between Italy and France: travel, unknown
    assert c["2024-03-20"] == "US"          # after last record


def test_chapters_option(apple):
    d = load(apple)
    pages = generate(d, Options(chapters=[("Early", "2024-01-01", "2024-06-30"), ("Late", "2024-07-01", "2025-05-14")]), ["chapters"])
    assert "Early" in pages[0][1] and "Late" in pages[0][1]


def test_html_written(apple, tmp_path):
    pages = generate(load(apple), Options(), ["calendar"])
    files = write(pages, str(tmp_path), formats=("html",))
    assert os.path.getsize(files[0]) > 10000


@pytest.mark.skipif(not playwright_ok()[0], reason="Playwright not installed")
def test_pdf_png(apple, tmp_path):
    pages = generate(load(apple), Options(), ["resting_hr"])
    files = write(pages, str(tmp_path), formats=("pdf", "png"), dpi=45)
    assert any(f.endswith(".pdf") for f in files) and any(f.endswith(".png") for f in files)


def test_web_app(apple, tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTHPOSTERS_HOME", str(tmp_path))
    import importlib
    import healthposters.web.app as webapp
    importlib.reload(webapp)
    app = webapp.create_app()
    c = app.test_client()
    assert c.get("/").status_code == 200
    with open(apple, "rb") as f:
        r = c.post("/jobs", data={"export": (f, "export.zip"), "person": "Test", "units": "metric", "home": "US"}, content_type="multipart/form-data")
    assert r.status_code == 302
    jid = r.headers["Location"].rstrip("/").split("/")[-1]
    for _ in range(120):
        s = c.get(f"/jobs/{jid}/status").get_json()
        if s["status"] in ("ready", "error"):
            break
        time.sleep(0.5)
    assert s["status"] == "ready", s
    page = c.get(f"/jobs/{jid}")
    assert page.status_code == 200 and b"calendar" in page.data
    assert c.get(f"/jobs/{jid}/poster/calendar.html").status_code == 200
    r = c.post(f"/jobs/{jid}/options", data={"person": "New name", "units": "imperial", "home": "US"})
    assert r.status_code == 302
    assert b"New name" in c.get(f"/jobs/{jid}/poster/calendar.html").data
    assert c.post(f"/jobs/{jid}/delete").status_code == 302


def test_old_pickles_still_load():
    import pickle
    from healthposters.model import HealthData
    d = HealthData(source="apple")
    del d.__dict__["hr_profile"], d.__dict__["hr_offset"]      # what an older version saved
    d2 = pickle.loads(pickle.dumps(d))
    assert d2.hr_profile.empty and generate(d2) == []


def test_apple_gps_routes_add_places(tmp_path):
    from .fixtures import apple_zip
    d = load(apple_zip(str(tmp_path / "e.zip"), days=60))
    gps = d.places[d.places["how"] == "GPS route"]
    # routes after the last tracked night become places, via the bundled borders
    assert len(gps) == 6 and set(gps.country) == {"US", "IT"}
    assert not set(gps.index) & set(d.nights.index)
    assert any("Location known for" in n for n in d.notes)


def test_garmin_offsets_fill_gaps(garmin):
    d = load(garmin)
    assert d.utc_offset.notna().sum() == 420 and set(d.utc_offset.unique()) == {-7, 1, 5.75}
    # days between the last US activity and the first Italy one are split by the watch's clock
    clock = d.places[d.places["how"].str.startswith("clock")]
    assert len(clock) > 5
    c = d.country_by_day()
    for day, cc in clock["country"].items():
        assert (cc == "US") == (d.utc_offset[day] == -7)


def test_place_gaps_lists_home_filled_stretches():
    import pandas as pd
    from healthposters.model import HealthData
    days = pd.date_range("2023-01-01", "2023-02-28")
    pl = pd.DataFrame({"country": ["GB"] * 10 + ["GB"] * 10, "tz": None, "how": "sleep"},
                      index=list(pd.date_range("2023-01-01", "2023-01-10")) + list(pd.date_range("2023-02-10", "2023-02-19")))
    d = HealthData(source="apple", daily=pd.DataFrame({"steps": 1000.0}, index=days), places=pl).with_places("GB")
    gaps = d.place_gaps()
    assert any(g["start"] == "2023-02-20" and g["filled_as"] == "GB" for g in gaps)   # home-filled tail
    # the Jan 11 - Feb 9 gap is counted as UK because the UK is on both sides; it is still listed, since a trip could hide there
    assert any(g["start"] == "2023-01-11" and g["basis"] == "between" and g["days"] == 30 for g in gaps)


def test_events_are_labelled(apple):
    pages = generate(load(apple), Options(events=[("2024-03-01", "Started new job")]), ["steps_barcode"])
    assert "Started new job" in pages[0][1] and "steps" in pages[0][1]


def test_google_timeline_fills_missing_trip(apple, tmp_path):
    from healthposters.loaders.timeline import load_timeline
    from .fixtures import takeout_semantic, timeline_json
    tl = load_timeline(timeline_json(str(tmp_path / "Timeline.json")))
    assert len(tl) == 14 and set(tl.country) == {"JP"} and set(tl.utc_offset) == {9.0}
    assert len(load_timeline(takeout_semantic(str(tmp_path / "takeout.zip")))) == 1
    from healthposters.model import HealthData
    days = pd.date_range("2024-03-01", "2024-05-31")
    pl = pd.DataFrame({"country": "US", "tz": None, "how": "sleep"}, index=list(pd.date_range("2024-03-01", "2024-04-09")) + list(pd.date_range("2024-05-01", "2024-05-31")))
    d = HealthData(source="apple", daily=pd.DataFrame({"steps": 1000.0}, index=days), places=pl)
    tl2 = pd.concat([tl, pd.DataFrame({"country": ["JP"], "utc_offset": [9.0], "tz": [None], "how": ["Google Timeline"]}, index=[pd.Timestamp("2024-03-05")])])
    after = d.with_places(None, [], tl2).country_by_day()
    assert after["2024-04-15"] == "JP"          # trip the export missed
    assert after["2024-03-05"] == "US"          # never overrides a recorded day


def test_diagnose_runs(apple, capsys):
    from healthposters.diagnose import diagnose
    diagnose(apple, home="US")
    out = capsys.readouterr().out
    assert "stretches without a recorded location" in out


def test_upload_folder_files_and_required_fields(apple, tmp_path, monkeypatch):
    import io
    import zipfile
    monkeypatch.setenv("HEALTHPOSTERS_HOME", str(tmp_path))
    import importlib
    import healthposters.web.app as webapp
    importlib.reload(webapp)
    c = webapp.create_app().test_client()
    page = c.get("/").data.decode()
    assert 'id="drop"' in page and 'name="path"' not in page
    assert 'id="person" name="person"' in page and "required" not in page.split('id="person"')[1].split(">")[0]
    assert 'id="bars"' not in page and 'id="dropbtn"' in page and page.count("/static/home/") >= 4
    assert "googleapis" not in page and "gstatic" not in page and "never leaves this computer" in page
    assert c.get("/static/fonts/dmsans-latin.woff2").status_code == 200
    z = zipfile.ZipFile(apple)
    members = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}

    def post(files, **form):
        data = {"export": [(io.BytesIO(b), n) for n, b in files.items()], "units": "metric", **form}
        return c.post("/jobs", data=data, content_type="multipart/form-data")
    # name and home are optional: home and units are guessed from the data
    r = post({"export.zip": open(apple, "rb").read()}, units="")
    assert r.status_code == 302 and "error=" not in r.headers["Location"]
    gid = r.headers["Location"].rstrip("/").split("/")[-1]
    # not an export
    r = post({"photo.jpg": b"x"}, person="A", home="US")
    assert "error=" in r.headers["Location"]
    # the unzipped folder, dropped whole (paths kept), and export.xml with its routes dropped loose
    loose = {n.split("/")[-1]: b for n, b in members.items()}
    for files in (members, loose):
        r = post(files, person="A", home="US")
        jid = r.headers["Location"].rstrip("/").split("/")[-1]
        assert "error" not in r.headers["Location"]
        for _ in range(120):
            s = c.get(f"/jobs/{jid}/status").get_json()
            if s["status"] in ("ready", "error"):
                break
            time.sleep(0.5)
        assert s["status"] == "ready", s
        from healthposters.web.explore import load_job_data
        data = load_job_data(jid, webapp._job_dir, webapp._meta)
        assert len(data.tracks) == 8          # route files found either way
    # the job sent without a home or units got both guessed from the data
    m = webapp._meta(gid)
    assert m["status"] == "ready" and set(m["guessed"]) == {"home", "units"}
    assert m["options"]["home"] and m["options"]["units"] in ("imperial", "metric")
    assert "the country with the most days in your data" in c.get(f"/jobs/{gid}").data.decode()


def test_guess_settings():
    import pandas as pd
    from types import SimpleNamespace
    from healthposters.web.app import _guess_settings
    d = SimpleNamespace(places=pd.DataFrame({"country": ["DE", "DE", "US"]}))
    o = {"home": "", "units": None}
    assert set(_guess_settings(d, o)) == {"home", "units"} and o == {"home": "DE", "units": "metric"}
    o = {"home": "GB", "units": None}
    assert _guess_settings(d, o) == ["units"] and o["units"] == "imperial"
    o = {"home": "FR", "units": "metric"}
    assert _guess_settings(d, o) == [] and o["home"] == "FR"


def test_wrapped_compares_with_the_year_before(apple):
    from healthposters.posters import render_one
    d = load(apple)                                  # 2024 in full, then 2025 up to mid-May
    pages = dict(render_one(d, Options(), "wrapped"))
    first, last = pages["wrapped-2024"], pages["wrapped-2025"]
    assert "vs 2023" not in first and "against" not in first      # nothing before 2024 to compare with
    assert "vs 2024" in last and ("▲" in last or "▼" in last or "same as 2024" in last)
    # 2025 isn't over, so it is compared with the same dates of 2024, and says so
    assert "over the same dates (1 Jan – 14 May)" in last


def test_poster_files_need_no_internet():
    """Poster files embed their font, so opening or rendering one never contacts another site."""
    from healthposters.render import standalone
    html = standalone("<div class='poster'>x</div>")
    assert "googleapis" not in html and "gstatic" not in html and "data:font/woff2;base64," in html


def test_desktop_reuses_only_the_same_version(monkeypatch):
    """A new app must not show the pages of an older copy still running on the usual port."""
    import threading
    from werkzeug.serving import make_server
    from healthposters import desktop
    from healthposters.web.app import create_app
    srv = make_server("127.0.0.1", 0, create_app(), threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert desktop._ours(srv.port)
        monkeypatch.setattr(desktop, "__version__", "0.0.1")
        assert not desktop._ours(srv.port)
    finally:
        srv.shutdown()
