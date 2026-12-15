"""Working out the country of days the export doesn't place directly."""
import copy

import numpy as np
import pandas as pd
import pytest

from healthposters import clock
from healthposters.demo import make_demo
from healthposters.loaders import load


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return load(make_demo(str(tmp_path_factory.mktemp("demo") / "export.zip")))


def _hide(d, ranges):
    d = copy.deepcopy(d)
    known = clock._known(d)
    hide = set()
    for a, b in ranges:
        hide |= set(pd.date_range(a, b))
    d.places = d.places.drop(index=[x for x in hide if x in d.places.index])
    return d, known, sorted(hide)


def test_stand_minutes():
    assert clock.stand_minute_for(5.5) == 30       # India: local hours start at :30 UTC
    assert clock.stand_minute_for(5.75) == 15      # Nepal
    assert clock.stand_minute_for(-3.5) == 30      # Newfoundland
    assert clock.stand_minute_for(1) == 0 and clock.stand_minute_for(-8) == 0
    assert clock.fmt_offset(5.75) == "UTC+5:45" and clock.fmt_offset(-8) == "UTC−8"


def test_loader_reads_clock_signals(demo):
    assert not demo.sleep_hourly.empty and demo.sleep_hourly.to_numpy().max() <= 60
    st = demo.stand_minute
    assert st.loc["2023-12-20", "minute"] == 30 and st.loc["2024-01-10", "minute"] == 15 and st.loc["2023-06-01", "minute"] == 0
    assert any(n.startswith("Clock check") for n in demo.notes)


def test_clock_fills_hidden_days_correctly(demo):
    truth = demo.places["country"]
    rng = np.random.default_rng(3)
    chg = truth.index[(truth != truth.shift()).to_numpy()][1:]
    ranges = [(c - pd.Timedelta(days=int(rng.integers(2, 8))), c + pd.Timedelta(days=int(rng.integers(1, 7)))) for c in chg]
    d, known, hidden = _hide(demo, ranges)
    unknown = int(d.country_by_day().isna().sum())
    n, rep = clock.fill(d, known=known)
    assert rep["used"]["rhythm"] and rep["used"]["stand"] and rep["used"]["sun"] and rep["precision"] >= 0.98
    assert rep["sun"]["false_reject"] == 0
    got = d.places.reindex(hidden)["country"].dropna()
    assert len(got) >= 0.5 * unknown                      # most hidden travel days come back
    t = truth.reindex(got.index)
    assert (got[t.notna()] == t[t.notna()]).all()         # and every one we can check is right
    assert set(d.places.loc[got.index, "how"]) <= {"daily rhythm matched the place before", "daily rhythm matched the place after",
                                                  "between days placed by their clock", "daylight ruled out the other side",
                                                  "watch’s hour marks ruled out the other side"}


def test_third_place_is_not_forced_into_a_neighbour(demo):
    # the whole India trip hidden: the gap runs from the USA to Nepal, and India must not become Nepal
    d, known, _ = _hide(demo, [("2023-12-14", "2024-01-08")])
    clock.fill(d, known=known)
    c = d.country_by_day()
    assert not (c.loc["2023-12-18":"2024-01-05"] == "NP").any()
    g = next(g for g in d.place_gaps(min_days=2) if g["start"] <= "2023-12-20" <= g["end"])
    # India was never recorded here, so the clues give a short list: the half-hour clocks where the sun was up
    assert "UTC+5:30" in g["clock"]["label"] and g["clock"]["away"] and "IN" in g["clock"]["guess"] and "NP" not in g["clock"]["guess"]
    assert "stand" in g["clock"]["evidence"] and "sun" in g["clock"]["evidence"]


def test_hidden_trip_between_home_days_is_not_counted_as_home(demo):
    # India and Nepal both hidden, home on both sides: the stand hours (:30, :45) rule the USA out
    d, known, _ = _hide(demo, [("2023-12-14", "2024-01-15")])
    clock.fill(d, known=known)
    c = d.with_places("US").country_by_day()
    assert c.loc["2023-12-18":"2024-01-12"].isna().all()
    gaps = d.with_places("US").place_gaps(min_days=2)
    india = next(g for g in gaps if g["start"] <= "2023-12-20" <= g["end"])
    nepal = next(g for g in gaps if g["start"] <= "2024-01-10" <= g["end"])
    assert india["end"] < "2024-01-08" and india["clock"]["guess"][0] == "IN"      # split where the minute changes
    assert nepal["clock"]["label"] == "UTC+5:45" and nepal["clock"]["guess"] == ["NP"]


def test_sun_rules_out_places():
    from healthposters.sun import possible
    t = pd.Timestamp("2024-12-20 14:00").value / 6e10          # 19:30 in India, 14:00 in London
    assert not possible([t], [t + 10], "IN")[0] and possible([t], [t + 10], "GB")[0]
    t = pd.Timestamp("2024-12-20 02:00").value / 6e10          # morning in Asia, night in Europe
    assert possible([t], [t + 10], "IN")[0] and not possible([t], [t + 10], "DE")[0]


def test_odd_time_zone_strings():
    from healthposters.geo import tz_country, tz_fixed_offset, tzinfo_for
    assert tz_country("Asia/Calcutta") == "IN" and tz_country("Asia/Katmandu") == "NP"
    assert tz_country("Asia/Ujung_Pandang") == "ID"
    assert tz_fixed_offset("GMT+0530") == 5.5 and tz_fixed_offset("UTC-3") == -3 and tz_fixed_offset("Asia/Kolkata") is None
    assert tzinfo_for("GMT+05:45") is not None and tzinfo_for("Nowhere/Else") is None


def test_clock_is_not_used_when_it_fails_its_test(demo):
    d = copy.deepcopy(demo)
    rng = np.random.default_rng(0)
    sh = d.steps_hourly.copy()
    sh[:] = np.array([rng.permutation(r) for r in sh.to_numpy()])     # no daily rhythm left
    d.steps_hourly, d.stand_minute, d.daylight = sh, pd.DataFrame(), pd.DataFrame()
    d, known, _ = _hide(d, [("2025-07-01", "2025-07-08")])
    n, rep = clock.fill(d, known=known)
    assert n == 0 and not rep["used"]["rhythm"]


def test_hidden_whole_hour_trip_found_by_rhythm(demo):
    # Japan (UTC+9) hidden with home on both sides and no daylight data: stand hours stay on :00,
    # so only the rhythm can tell; it must rule the USA out for the trip and nothing else
    d = copy.deepcopy(demo)
    d.daylight = pd.DataFrame()
    d, known, _ = _hide(d, [("2023-04-01", "2023-04-25")])
    n, rep = clock.fill(d, known=known)
    assert rep["used"]["away"]
    out = d.not_here
    trip = out.loc["2023-04-08":"2023-04-19"]
    assert len(trip) >= 8 and (trip == "US").all()
    assert not len(out.loc["2023-04-01":"2023-04-06"]) and not len(out.loc["2023-04-21":"2023-04-25"])
    c = d.with_places("US").country_by_day()
    assert c.loc["2023-04-10":"2023-04-17"].isna().all() and (c.loc["2023-04-01":"2023-04-05"] == "US").all()
    g = next(g for g in d.with_places("US").place_gaps(min_days=2) if g["start"] <= "2023-04-12" <= g["end"])
    assert g["clock"]["away"] and "JP" in g["clock"]["guess"][:3]


def test_hints_dont_offer_far_away_giants(demo):
    # the India trip hidden: daylight seen from one place a day can't be the USA (Hawaii fits some
    # records, Alaska others, but no single place fits a day of Indian daylight)
    d, known, _ = _hide(demo, [("2023-12-14", "2024-01-08")])
    clock.fill(d, known=known)
    g = next(g for g in d.place_gaps(min_days=2) if g["start"] <= "2023-12-20" <= g["end"])
    assert "US" not in g["clock"]["guess"] and "AQ" not in g["clock"]["guess"]
