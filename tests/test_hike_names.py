"""Hike names and places from the bundled map data (summits, passes, trails, parks, regions)."""
import numpy as np

from healthposters import poi


def _line(a, b, n=200):
    return np.linspace(a[0], b[0], n), np.linspace(a[1], b[1], n)


def test_summit_names_a_hike_that_reaches_it():
    # Ben Nevis: up from Glen Nevis to the summit and back
    la, lo = _line((56.8000, -5.0700), (56.7969, -5.0036))
    la, lo = np.r_[la, la[::-1]], np.r_[lo, lo[::-1]]
    ele = np.r_[np.linspace(50, 1340, 200), np.linspace(1340, 50, 200)]
    info = poi.describe(la, lo, ele, hi=199)
    assert any(p["name"] == "Ben Nevis" and p["kind"] == "peak" for p in info["pois"])
    assert info["region"]["name"] == "Highland"
    assert poi.name_for(info, 1, 199, 1340) == "Ben Nevis"


def test_pass_names_a_hike_and_park_is_found():
    # Cascade Pass, North Cascades National Park (Washington)
    la, lo = _line((48.4757, -121.0750), (48.4655, -121.0632))
    ele = np.linspace(1100, 1650, 200)
    info = poi.describe(la, lo, ele, hi=199)
    assert info["region"]["name"] == "Washington"
    assert any("North Cascades" in p for p in info["parks"])
    assert poi.name_for(info, 1, 199, 1650) == "Cascade Pass"


def test_trek_names_and_nothing_nearby():
    info = {"pois": [{"kind": "saddle", "name": "Thorong La", "ele": 5416, "i": 50}], "trails": []}
    assert poi.name_for(info, 6, 52, 5420) == "Trek over Thorong La"
    info["trails"] = [{"name": "Annapurna Circuit Trek", "i": 3}]
    assert poi.name_for(info, 6, 52, 5420) == "Annapurna Circuit"
    # a summit far below the high point doesn't name a trek
    assert poi.name_for({"pois": [{"kind": "peak", "name": "Low Hill", "ele": 900, "i": 9}], "trails": []}, 4, 52, 4000) is None
    # the middle of the ocean
    la, lo = _line((0.0, -140.0), (0.01, -140.01))
    info = poi.describe(la, lo, np.zeros(200))
    assert info["pois"] == [] and info["region"] is None and poi.name_for(info, 1, 0, 0) is None


def test_trail_and_place_names_read_well():
    assert poi.trail_name("Colchuck Lake Trailhead") == "Colchuck Lake"
    assert poi.trail_name("Lukla - Everest Base Camp Trekking Route") == "Everest Base Camp"
    assert poi.trail_name("Mirror Lake Trailhead - Mt Hood National Forest") == "Mirror Lake"
    assert poi.trail_name("Skyline Trail") == "Skyline Trail"
    assert poi.clean("Nathu La 乃堆拉山口") == "Nathu La"
    assert poi.short_park("Parco Naturale Tre Cime - Naturpark Drei Zinnen") == "Parco Naturale Tre Cime"
    assert poi.short_park("Mount Rainier National Park") == "Mount Rainier National Park"
