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
    assert poi.name_for(info, 1, 199, 1650, np.linspace(0, 1.6, 200)) == "Cascade Pass"


def _loop(cx, cy, r, a0, a1, n=400):
    t = np.linspace(a0, a1, n)
    return cy + r * np.sin(t), cx + r * np.cos(t) / np.cos(np.radians(cy))


def test_route_names_need_the_whole_route(monkeypatch):
    # an "O" circuit (a whole loop) and a "W" route (half of it), both named
    o_la, o_lo = _loop(-72.0, -51.0, 0.15, 0, 2 * np.pi)
    w_la, w_lo = _loop(-72.0, -51.0, 0.15, 0, np.pi)
    fake = [("O Circuit", [np.c_[o_lo, o_la]], (o_lo.min(), o_lo.max(), o_la.min(), o_la.max())),
            ("W Trek", [np.c_[w_lo, w_la]], (w_lo.min(), w_lo.max(), w_la.min(), w_la.max()))]
    monkeypatch.setattr(poi, "_routes", lambda: fake)
    assert poi.match_route(o_la, o_lo)["name"] == "O Circuit"       # walked the whole loop: not the W
    assert poi.match_route(w_la, w_lo)["name"] == "W Trek"          # walked half: not the O
    q_la, q_lo = _loop(-72.0, -51.0, 0.15, 0, np.pi / 4)            # a day on part of it: neither
    assert poi.match_route(q_la, q_lo) is None
    assert poi.match_route(q_la, q_lo, multi_day=True) is None      # nor for a trek: too little of it
    assert poi.name_for({"route": {"name": "Manaslu Circuit Trek"}}, 12, 0, 5000) == "Manaslu Circuit"


def test_bundled_routes_name_known_treks():
    names = [r[0] for r in poi._routes()]
    assert "Manaslu Circuit" in names and "Peaks of the Balkans" in names and "O Circuit" in names


def test_no_sure_name_falls_back_to_the_place():
    # a trek is named only by a route, not by the pass it crossed
    info = {"pois": [{"kind": "saddle", "name": "Thorong La", "ele": 5416, "i": 50}], "route": None}
    assert poi.name_for(info, 6, 52, 5420) is None
    # a day hike's summit must be at the high point
    along = np.arange(100) * 0.1
    info = {"pois": [{"kind": "peak", "name": "Far Peak", "ele": 3000, "i": 10}]}
    assert poi.name_for(info, 1, 90, 3000, along) is None and poi.name_for(info, 1, 15, 3000, along) == "Far Peak"
    assert poi.place_name({"region": {"name": "Himachal Pradesh"}, "parks": []}, "India") == "Himachal Pradesh, India"
    assert poi.place_name({"region": None, "parks": ["Yosemite National Park"], "park_share": .9}, "USA") == "Yosemite National Park"
    assert poi.place_name({"region": {"name": "California"}, "parks": ["Yosemite National Park"], "park_share": .2}, "USA") == "California, USA"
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
