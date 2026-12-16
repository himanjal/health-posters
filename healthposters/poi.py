"""Names and places for hikes, from map data bundled with the app (nothing is looked up online).

- ``routes.json.gz``: named hiking routes from OpenStreetMap (the Manaslu Circuit, the Tour du Mont
  Blanc, ...), as simplified lines.
- ``pois.tsv.gz``: named peaks, volcanoes, hills and mountain passes with their heights, and named
  trailheads (from Overture Maps).
- ``parks.json.gz``: national park boundaries (Overture Maps).
- ``regions.json.gz``: states and provinces (Natural Earth, public domain).
All built by ``packaging/build_places.py``.

``describe(lat, lon, ele)`` says what a route went past: a named route it followed, the peaks it
reached, the passes it crossed, the trailhead, the state or province and the national park.
``name_for`` names a hike only when it is sure: a named route the hike followed end to end (it
keeps to the route, and covers most of it: walking half of a longer route isn't that route), or for
a day hike the summit or pass at its high point. Otherwise ``place_name`` gives the place instead:
the national park, or the state and country ("Himachal Pradesh, India").
"""
from __future__ import annotations

import gzip
import json
import math
import re
from functools import lru_cache
from importlib import resources

import numpy as np

CELL = 0.1                  # degrees: the grid the points are filed under
REACH_KM = 0.15             # a summit or pass this close to the route was reached
REACH_NEAR_KM = 0.5         # ... or this close, when the route reached its height
TRAILHEAD_KM = 0.4          # a trailhead this close to where the hike began
ROUTE_KM = 0.25             # a hike point this close to a route's line is on the route
ROUTE_ON, ROUTE_COVER = 0.7, 0.5   # share of the hike on the route, and of the route walked
TREK_ON, TREK_KM, TREK_ALL = 0.55, 50.0, 0.9   # a trek on a route for a good part: share of the trek, and km or share of the route
TOP_ALONG_KM = 1.0          # a summit or pass names a hike only this close (along the way) to its high point
KINDS = {"peak": "Peak", "volcano": "Volcano", "hill": "Hill", "saddle": "Pass", "trail": "Trail"}
TREKKY = re.compile(r"\b(circuit|traverse|peaks of|haute route|base camp)\b", re.I)
TAIL = re.compile(r"\s+(mountain path|mountain track|tourist path|pony track|trail\s*head|trailhead|trail|trekking route|trek route|trekking|trek|route|path|parking( lot)?)\.?$", re.I)


def _data(name):
    try:
        return resources.files("healthposters.data").joinpath(name).read_bytes()
    except (FileNotFoundError, OSError):
        return None


@lru_cache(None)
def _points():
    """kind, name, lat, lon, height (nan when not known), and a grid of cells -> row numbers."""
    raw = _data("pois.tsv.gz")
    if not raw:
        return None
    kinds, names, lat, lon, ele = [], [], [], [], []
    for line in gzip.decompress(raw).decode("utf-8").splitlines():
        p = line.split("\t")
        if len(p) < 4:
            continue
        kinds.append(p[0]); names.append(p[1]); lat.append(float(p[2])); lon.append(float(p[3]))
        ele.append(float(p[4]) if len(p) > 4 and p[4] else math.nan)
    lat = np.array(lat); lon = np.array(lon)
    cells: dict[tuple[int, int], list[int]] = {}
    for i, key in enumerate(zip(np.floor(lat / CELL).astype(int).tolist(), np.floor(lon / CELL).astype(int).tolist())):
        cells.setdefault(key, []).append(i)
    return {"kind": kinds, "name": names, "lat": lat, "lon": lon, "ele": np.array(ele),
            "cells": {k: np.array(v) for k, v in cells.items()}}


@lru_cache(None)
def _shapes(name):
    """[(label, extra, [rings]), ...] with each ring (xs, ys, bbox) for point-in-polygon tests."""
    raw = _data(name)
    if not raw:
        return []
    out = []
    for label, extra, parts in json.loads(gzip.decompress(raw)):
        rings = []
        for hole, flat in parts:
            a = np.asarray(flat, dtype=float).reshape(-1, 2) / 1000.0
            rings.append((bool(hole), a[:, 0], a[:, 1], a[:, 0].min(), a[:, 0].max(), a[:, 1].min(), a[:, 1].max()))
        bb = (min(r[3] for r in rings), max(r[4] for r in rings), min(r[5] for r in rings), max(r[6] for r in rings))
        out.append((label, extra, rings, bb))
    return out


def _inside(x, y, xs, ys) -> bool:
    x0, y0, x1, y1 = xs, ys, np.roll(xs, -1), np.roll(ys, -1)
    cross = (y0 > y) != (y1 > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
    return bool(np.count_nonzero(cross & (x < xi)) % 2)


def _containing(name, lat, lon):
    """Every shape (label, extra) the point falls in, smallest first."""
    hits = []
    for label, extra, rings, (x0, x1, y0, y1) in _shapes(name):
        if not (x0 <= lon <= x1 and y0 <= lat <= y1):
            continue
        n = 0
        for hole, xs, ys, a, b, c, d in rings:
            if a <= lon <= b and c <= lat <= d and _inside(lon, lat, xs, ys):
                n += -1 if hole else 1
        if n > 0:
            hits.append(((x1 - x0) * (y1 - y0), label, extra))
    return [(label, extra) for _, label, extra in sorted(hits)]


def region(lat: float, lon: float) -> dict | None:
    """The state or province a point is in: {"name", "type"} ("State", "Province", ...)."""
    hit = _containing("regions.json.gz", lat, lon)
    return {"name": hit[0][0], "type": hit[0][1]} if hit else None


def parks(lat, lon) -> list[str]:
    """National parks that a route (arrays of points) runs through, in the order it enters them."""
    out = []
    k = np.unique(np.linspace(0, len(lat) - 1, min(len(lat), 40)).astype(int))
    for i in k:
        for label, _ in _containing("parks.json.gz", float(lat[i]), float(lon[i])):
            if label not in out:
                out.append(label)
    return out


@lru_cache(None)
def _routes():
    """[(name, [parts as (n, 2) lon/lat arrays], bbox)]; lines are filled in only when a hike is near."""
    raw = _data("routes.json.gz")
    if not raw:
        return []
    out = []
    for name, parts in json.loads(gzip.decompress(raw)):
        arrs = [np.cumsum(np.asarray(flat, dtype=np.int64).reshape(-1, 2), axis=0) / 1e4 for flat in parts]   # stored as steps
        lo = min(a[:, 0].min() for a in arrs); hi = max(a[:, 0].max() for a in arrs)
        la = min(a[:, 1].min() for a in arrs); lb = max(a[:, 1].max() for a in arrs)
        out.append((name, arrs, (lo, hi, la, lb)))
    return out


def _dense(arrs, ref, step=0.1):
    """A route's points in km (x, y), with a point at least every ``step`` km along it."""
    xs, ys = [], []
    for a in arrs:
        x, y = a[:, 0] * 111.32 * ref, a[:, 1] * 110.57
        seg = np.hypot(np.diff(x), np.diff(y))
        n = np.maximum(1, np.ceil(seg / step).astype(int))
        j = np.repeat(np.arange(len(seg)), n)
        t = np.arange(len(j)) - np.repeat(np.r_[0, np.cumsum(n)[:-1]], n)
        f = t / np.repeat(n, n)
        xs += [x[j] + (x[j + 1] - x[j]) * f, x[-1:]]; ys += [y[j] + (y[j + 1] - y[j]) * f, y[-1:]]
    return np.concatenate(xs), np.concatenate(ys)


def _share_near(ax, ay, bx, by, tol):
    """The share of points a within ``tol`` (same units) of any point b."""
    hit = np.zeros(len(ax), dtype=bool)
    for s in range(0, len(bx), 1500):
        d = (ax[:, None] - bx[None, s:s + 1500]) ** 2 + (ay[:, None] - by[None, s:s + 1500]) ** 2
        hit |= d.min(1) <= tol * tol
    return float(hit.mean()) if len(ax) else 0.0


def match_route(lat, lon, multi_day: bool = False) -> dict | None:
    """The named route a hike followed: {"name", "on", "cover", "km"}, or None.

    Sure: the hike keeps to the route (``ROUTE_ON`` of it within ``ROUTE_KM``) and walks most of it
    (``ROUTE_COVER``), so a trek that follows half of a longer circuit, or a day hike on a
    long-distance trail, isn't named for it. Of several, the one the hike keeps to best.
    A trek can also be named for a route it followed for a good part (``TREK_ON`` of the trek, and
    ``TREK_KM`` or ``TREK_ALL`` of the route): a variant of the Peaks of the Balkans is still that
    trek, and so is Annapurna Base Camp with a side trek added."""
    R = _routes()
    lat = np.asarray(lat, dtype=float); lon = np.asarray(lon, dtype=float)
    ok = np.isfinite(lat) & np.isfinite(lon)
    if not R or ok.sum() < 2:
        return None
    lat, lon = lat[ok], lon[ok]
    ref = math.cos(math.radians(float(lat.mean())))
    x, y = lon * 111.32 * ref, lat * 110.57
    d = np.r_[0, np.cumsum(np.hypot(np.diff(x), np.diff(y)))]
    k = np.unique(np.searchsorted(d, np.arange(0, d[-1], 0.1)))      # a point every 100 m
    hx, hy = x[k], y[k]
    pad = 0.02
    x0, x1, y0, y1 = lon.min() - pad / ref, lon.max() + pad / ref, lat.min() - pad, lat.max() + pad
    sure, loose = [], []
    for name, arrs, (a, b, c, e) in R:
        if b < x0 or a > x1 or e < y0 or c > y1:
            continue
        px, py = _dense(arrs, ref)
        on = _share_near(hx, hy, px, py, ROUTE_KM)
        if on < min(ROUTE_ON, TREK_ON):
            continue
        cover = _share_near(px, py, hx, hy, ROUTE_KM)
        km = cover * len(px) * 0.1                      # about how much of the route was walked
        m = {"name": name, "on": round(on, 3), "cover": round(cover, 3), "km": round(km, 1)}
        if on >= ROUTE_ON and cover >= ROUTE_COVER:
            sure.append(m)
        elif multi_day and on >= TREK_ON and (km >= TREK_KM or cover >= TREK_ALL):
            loose.append(m)
    if sure:
        return max(sure, key=lambda m: (round(m["on"], 2), m["cover"]))
    if loose:
        return max(loose, key=lambda m: (round(m["on"], 2), m["km"]))
    return None


def _near_route(lat, lon, rows, P):
    """For each point row: the distance in km to the nearest route point and that point's index."""
    ref = math.cos(math.radians(float(np.nanmean(lat))))
    rx, ry = lon * 111.32 * ref, lat * 110.57
    px, py = P["lon"][rows] * 111.32 * ref, P["lat"][rows] * 110.57
    best = np.full(len(rows), np.inf); at = np.zeros(len(rows), dtype=int)
    for s in range(0, len(rx), 2000):
        d = np.hypot(px[:, None] - rx[None, s:s + 2000], py[:, None] - ry[None, s:s + 2000])
        j = d.argmin(1); dj = d[np.arange(len(rows)), j]
        better = dj < best
        best[better] = dj[better]; at[better] = j[better] + s
    return best, at


def _candidates(lat, lon, pad_km):
    P = _points()
    if P is None:
        return P, np.array([], dtype=int)
    padlat = pad_km / 110.57
    padlon = pad_km / (111.32 * max(0.05, math.cos(math.radians(float(np.nanmean(lat))))))
    a0, a1 = int(math.floor((np.nanmin(lat) - padlat) / CELL)), int(math.floor((np.nanmax(lat) + padlat) / CELL))
    b0, b1 = int(math.floor((np.nanmin(lon) - padlon) / CELL)), int(math.floor((np.nanmax(lon) + padlon) / CELL))
    if (a1 - a0 + 1) * (b1 - b0 + 1) > 40000:         # a route that spans a continent: a GPS glitch
        return P, np.array([], dtype=int)
    rows = [P["cells"][(a, b)] for a in range(a0, a1 + 1) for b in range(b0, b1 + 1) if (a, b) in P["cells"]]
    return P, (np.concatenate(rows) if rows else np.array([], dtype=int))


def describe(lat, lon, ele, hi: int | None = None, multi_day: bool = False) -> dict:
    """What a route passed: {"pois": [{"kind", "name", "ele", "i", "km"}], "route", "trailhead",
    "region", "parks", "park_share"}. ``i`` is the index of the nearest route point; ``ele`` the summit's height
    when the map has it, else the route's height there."""
    lat = np.asarray(lat, dtype=float); lon = np.asarray(lon, dtype=float); ele = np.asarray(ele, dtype=float)
    ok = np.isfinite(lat) & np.isfinite(lon)
    out = {"pois": [], "route": None, "trailhead": None, "region": None, "parks": [], "park_share": 0.0}
    if ok.sum() < 2:
        return out
    idx = np.flatnonzero(ok)
    step = max(1, len(idx) // 6000)
    k = idx[::step]
    la, lo = lat[k], lon[k]
    out["region"] = region(float(la[0]), float(lo[0]))
    out["parks"] = parks(la, lo)
    if out["parks"]:
        s = np.unique(np.linspace(0, len(la) - 1, min(len(la), 30)).astype(int))
        out["park_share"] = float(np.mean([any(lb == out["parks"][0] for lb, _ in _containing("parks.json.gz", float(la[i]), float(lo[i]))) for i in s]))
    out["route"] = match_route(la, lo, multi_day)
    P, rows = _candidates(la, lo, REACH_NEAR_KM)
    if not len(rows):
        return out
    dist, at = _near_route(la, lo, rows, P)
    at = k[at]
    seen = set()
    for r, dk, i in sorted(zip(rows.tolist(), dist.tolist(), at.tolist()), key=lambda x: x[1]):
        kind, name = P["kind"][r], P["name"][r]
        h = P["ele"][r]
        reach = REACH_KM
        # a summit a little off the route still counts when the route got up to its height
        if kind != "trail" and np.isfinite(h) and np.isfinite(ele[i]) and abs(ele[i] - h) <= 60:
            reach = REACH_NEAR_KM
        if (kind, name) in seen or dk > reach:
            continue
        if kind == "trail":
            continue
        seen.add((kind, name))
        out["pois"].append({"kind": kind, "name": name, "ele": float(h) if np.isfinite(h) else float(ele[i]), "i": int(i), "km": round(dk, 3)})
    out["pois"].sort(key=lambda p: p["i"])
    # the trailhead: a named trail or trailhead near where the walk began
    s_lat, s_lon = lat[idx[0]], lon[idx[0]]
    ref = math.cos(math.radians(float(s_lat)))
    trails = [r for r in rows.tolist() if P["kind"][r] == "trail"]
    if trails:
        t = np.array(trails)
        d0 = np.hypot((P["lon"][t] - s_lon) * 111.32 * ref, (P["lat"][t] - s_lat) * 110.57)
        j = int(d0.argmin())
        if d0[j] <= TRAILHEAD_KM:
            out["trailhead"] = P["name"][int(t[j])]
    return out


def name_for(info: dict, days: int, hi: int, top: float, along=None) -> str | None:
    """A name only when the map is sure, else None (then use ``place_name``).

    A named route the hike followed (``match_route``); for a day hike, the summit or pass at its
    high point: as high as the top (within 100 m) and within ``TOP_ALONG_KM`` of it along the way
    (``along``: km walked at each point)."""
    if info.get("route"):
        return trail_name(info["route"]["name"])
    if days > 1:
        return None
    cand = [p for p in info.get("pois", []) if p["kind"] != "hill" and p["ele"] >= top - 100]
    if along is not None:
        cand = [p for p in cand if abs(along[p["i"]] - along[hi]) <= TOP_ALONG_KM]
    if not cand:
        return None
    return clean(min(cand, key=lambda p: abs(p["i"] - hi))["name"])


def place_name(info: dict, country: str) -> str:
    """The place, when there's no name: the national park the hike is mostly in, else the state or
    province and the country ("Himachal Pradesh, India"), else the country."""
    if info.get("parks") and info.get("park_share", 0) >= 0.5:
        return info["parks"][0]
    reg = (info.get("region") or {}).get("name")
    if reg and country:
        return f"{clean(reg)}, {country}"
    return reg or country or "Hike"


def trail_name(name: str) -> str:
    """A hike's name from a trail's: "Colchuck Lake Trailhead" -> "Colchuck Lake", "Lukla - Everest
    Base Camp Trekking Route" -> "Everest Base Camp", "Lakes Trail in Sequoia National Park" -> "Lakes"."""
    name = clean(name)
    parts = [p.strip() for p in re.split(r"\s+[-–—|]\s+|\s*\(|:\s+", name) if p.strip()]
    if len(parts) > 1:
        name = next((p for p in parts if TREKKY.search(p)), max(parts[:2], key=lambda p: (bool(TAIL.search(p)), len(p))))
    name = re.sub(r"\s+(in|at|near)\s+.*(national|state|park|forest|wilderness).*$", "", name, flags=re.I)
    cut = False
    for _ in range(2):
        short = TAIL.sub("", name).strip(" ,-")
        if len(short) >= 3 and short != name:
            name, cut = short, True
    name = name.rstrip(")").strip()
    return name + " Trail" if cut and len(name.split()) == 1 else name


def short_park(name: str) -> str:
    """One name for a park named in several languages ("Parch Natural ... - Naturpark ... - Parco ...")."""
    name = clean(name)
    parts = [p.strip() for p in re.split(r"\s+[-–/|]\s+", name) if p.strip()]
    if len(parts) < 2:
        return name
    return next((p for p in parts if re.search(r"\b(National|Park|Reserve|Monument|Forest)\b", p)), parts[0])


def clean(name: str) -> str:
    """A name as people say it: drop a second spelling in another script ("Nathu La 乃堆拉山口")."""
    words = name.split()
    latin = [w for w in words if not re.search(r"[\u0590-\u07ff\u0900-\u0dff\u0e00-\u0fff\u3000-\u9fff\uac00-\ud7af]", w)]
    return " ".join(latin) if latin and len(latin) < len(words) else name


def have_data() -> bool:
    return _points() is not None
