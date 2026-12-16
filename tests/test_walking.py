"""The walking-health poster and the iPhone walking measures it reads."""
import zipfile

import numpy as np
import pandas as pd

from healthposters.loaders import load
from healthposters.model import HealthData
from healthposters.posters import Options, catalogue, render_one
from healthposters.posters.walking import _pace_adjusted_hr


def _export(path, records):
    xml = ('<?xml version="1.0" encoding="UTF-8"?><HealthData locale="en_US"><ExportDate value="2025-01-01 00:00:00 -0500"/>'
           + "".join(records) + "</HealthData>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("apple_health_export/export.xml", xml)
    return str(path)


def test_apple_walking_measures_load_in_canonical_units(tmp_path):
    rec = lambda t, u, v, h=12: (f'<Record type="HKQuantityTypeIdentifier{t}" sourceName="iPhone" unit="{u}" '
                                 f'startDate="2024-03-05 {h}:00:00 -0500" endDate="2024-03-05 {h}:00:00 -0500" value="{v}"/>')
    d = load(_export(tmp_path / "e.zip", [
        rec("WalkingStepLength", "in", 26), rec("WalkingStepLength", "in", 28, 13),
        rec("WalkingDoubleSupportPercentage", "%", 0.31),
        rec("WalkingAsymmetryPercentage", "%", 0), rec("WalkingAsymmetryPercentage", "%", 0.1, 13),
        rec("AppleWalkingSteadiness", "%", 0.9),
        rec("StairAscentSpeed", "ft/s", 1.0), rec("StairDescentSpeed", "ft/s", 2.0),
    ]))
    day = d.daily.loc["2024-03-05"]
    assert np.isclose(day.step_len_cm, 27 * 2.54)            # inches -> cm, the day's mean
    assert np.isclose(day.double_support_pct, 31)            # Apple stores percentages as 0-1
    assert np.isclose(day.asymmetry_pct, 5)
    assert np.isclose(day.steadiness_pct, 90)
    assert np.isclose(day.stair_up_ms, 0.3048) and np.isclose(day.stair_down_ms, 0.6096)


def _walker(days=900, end="2025-06-03"):
    """A person who gets a little faster and steadier over the years; walks briskly some days."""
    rnd = np.random.default_rng(3)
    idx = pd.date_range(end=end, periods=days, freq="D")
    t = np.linspace(0, 1, days)
    speed = 4.6 + 0.4 * t + rnd.normal(0, 0.2, days)
    D = pd.DataFrame({
        "walk_speed_kmh": speed,
        "step_len_cm": 66 + 3 * t + rnd.normal(0, 1, days),
        "double_support_pct": 31.5 - 1.5 * t + rnd.normal(0, .5, days),
        "asymmetry_pct": np.where(rnd.random(days) < .3, rnd.uniform(2, 15, days), 0.0),
        "steadiness_pct": np.where(np.arange(days) % 7 == 0, 88 + 4 * t, np.nan),
        "stair_up_ms": 0.30 + 0.03 * t + rnd.normal(0, .02, days),
        # fitter heart over time, and faster walks push heart rate up
        "walking_hr": 110 - 8 * t + 12 * (speed - 4.8) + rnd.normal(0, 2, days),
    }, index=idx)
    return HealthData(source="apple", daily=D)


def test_walking_poster_renders_in_both_units():
    d = _walker()
    assert {c["id"]: c for c in catalogue(d)}["walking"]["available"]
    for units, speed_unit, len_unit in (("imperial", "mph", ">in<"), ("metric", "km/h", ">cm<")):
        [(slug, html)] = render_one(d, Options(units=units), "walking")
        assert slug == "walking" and "How I walk" in html
        for title in ("Step length", "Both feet on the ground", "Walking steadiness", "Uneven steps", "Climbing stairs", "Heart rate on walks"):
            assert title in html, title
        assert speed_unit in html and len_unit in html
        assert "nan" not in html.lower().replace("nanos", "")
    # a better trend shows as green with an arrow, for both "higher is better" and "lower is better" measures
    html = render_one(d, Options(), "walking")[0][1]
    assert "▲" in html and "▼" in html and "#2F6B55" in html


def test_a_half_finished_month_is_not_the_fastest():
    d = _walker(end="2025-06-03")                  # June has three days so far
    d.daily.loc["2025-06-01":, "walk_speed_kmh"] = 7.0   # ...and they happen to be very fast
    html = render_one(d, Options(units="metric"), "walking")[0][1]
    assert "Fastest month: Jun 2025" not in html and "Fastest month:" in html


def test_walking_heart_rate_is_compared_at_the_same_pace():
    D = _walker().daily
    adj, usual = _pace_adjusted_hr(D)
    assert 4.7 < usual < 5.0
    # once pace is taken out, the spread left is mostly the day-to-day noise, and the fitness trend remains
    assert adj.std() < D.walking_hr.std()
    assert adj.iloc[-90:].mean() < adj.iloc[:90].mean() - 5


def test_walking_poster_needs_walking_speed():
    D = pd.DataFrame({"steps": np.full(200, 8000.0)}, index=pd.date_range("2024-01-01", periods=200))
    ok = {c["id"]: c for c in catalogue(HealthData(source="garmin", daily=D))}["walking"]
    assert not ok["available"] and "walking speed" in ok["reason"]
    # speed alone is enough: the cards just leave out what isn't there
    d = HealthData(source="apple", daily=_walker().daily[["walk_speed_kmh"]])
    html = render_one(d, Options(), "walking")[0][1]
    assert "Walking speed" in html and "Step length" not in html
