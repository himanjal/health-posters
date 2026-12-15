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
    assert rep["rhythm_used"] and rep["stand_used"] and rep["precision"] >= 0.98
    got = d.places.reindex(hidden)["country"].dropna()
    assert len(got) >= 0.5 * unknown                      # most hidden travel days come back
    t = truth.reindex(got.index)
    assert (got[t.notna()] == t[t.notna()]).all()         # and every one we can check is right
    assert set(d.places.loc[got.index, "how"]) <= {"daily rhythm matched the place before", "daily rhythm matched the place after",
                                                  "between days placed by their rhythm"} | {h for h in d.places["how"] if "hour marks" in str(h)}


def test_third_place_is_not_forced_into_a_neighbour(demo):
    # the whole India trip hidden: the gap runs from the USA to Nepal, and India must not become Nepal
    d, known, _ = _hide(demo, [("2023-12-14", "2024-01-08")])
    clock.fill(d, known=known)
    c = d.country_by_day()
    assert not (c.loc["2023-12-18":"2024-01-05"] == "NP").any()
    g = next(g for g in d.place_gaps(min_days=2) if g["start"] <= "2023-12-20" <= g["end"])
    assert g["clock"]["label"] == "UTC+5:30" and g["clock"]["exact"] and g["clock"]["away"] and "IN" in g["clock"]["guess"]


def test_clock_is_not_used_when_it_fails_its_test(demo):
    d = copy.deepcopy(demo)
    rng = np.random.default_rng(0)
    sh = d.steps_hourly.copy()
    sh[:] = np.array([rng.permutation(r) for r in sh.to_numpy()])     # no daily rhythm left
    d.steps_hourly, d.sleep_hourly, d.stand_minute = sh, pd.DataFrame(), pd.DataFrame()
    d, known, _ = _hide(d, [("2025-07-01", "2025-07-08")])
    n, rep = clock.fill(d, known=known)
    assert n == 0 and not rep.get("rhythm_used")
