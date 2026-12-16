"""Names and places for hikes, from map data bundled with the app (nothing is looked up online).

- ``pois.tsv.gz``: named peaks, volcanoes, hills and mountain passes with their heights, and named
  hiking trails and trailheads (from Overture Maps, built by ``packaging/build_places.py``).
- ``parks.json.gz``: national park boundaries (Overture Maps).
- ``regions.json.gz``: states and provinces (Natural Earth, public domain).

``describe(lat, lon, ele)`` says what a route went past: the peaks it reached, the passes it
crossed, the trailhead it started from, the state or province and the national park. ``name_for``
turns that into a name: the summit or pass at the hike's high point, else the trail it started on,
else the nearest summit. Hikes the person renamed keep their own name.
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
TRAIL_KM = 0.3              # a named trail this close to the route was walked
TRAILHEAD_KM = 0.4          # a trailhead this close to where the hike began
NEAR_KM = 6.0               # for "near X" when nothing was reached
KINDS = {"peak": "Peak", "volcano": "Volcano", "hill": "Hill", "saddle": "Pass", "trail": "Trail"}
TRAILY = re.compile(r"\b(trail|trailhead|track|path|trek|circuit|loop|route|way|hike|walk|sentier|sendero|"
                    r"wanderweg|weg|randonn[ée]e|camino|via)\b", re.I)
TREKKY = re.compile(r"\b(circuit|traverse|peaks of|haute route|base camp)\b", re.I)
TAIL = re.compile(r"\s+(trail\s*head|trailhead|trail|trekking route|trek route|trekking|trek|route|path|parking( lot)?)\.?$", re.I)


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


def describe(lat, lon, ele, hi: int | None = None) -> dict:
    """What a route passed: {"pois": [{"kind", "name", "ele", "i", "km"}], "trailhead", "near",
    "region", "parks"}. ``i`` is the index of the nearest route point; ``ele`` the summit's height
    when the map has it, else the route's height there."""
    lat = np.asarray(lat, dtype=float); lon = np.asarray(lon, dtype=float); ele = np.asarray(ele, dtype=float)
    ok = np.isfinite(lat) & np.isfinite(lon)
    out = {"pois": [], "trails": [], "trailhead": None, "near": None, "region": None, "parks": []}
    if ok.sum() < 2:
        return out
    idx = np.flatnonzero(ok)
    step = max(1, len(idx) // 6000)
    k = idx[::step]
    la, lo = lat[k], lon[k]
    out["region"] = region(float(la[0]), float(lo[0]))
    out["parks"] = parks(la, lo)
    P, rows = _candidates(la, lo, NEAR_KM)
    if not len(rows):
        return out
    dist, at = _near_route(la, lo, rows, P)
    at = k[at]
    seen = set()
    for r, dk, i in sorted(zip(rows.tolist(), dist.tolist(), at.tolist()), key=lambda x: x[1]):
        kind, name = P["kind"][r], P["name"][r]
        h = P["ele"][r]
        reach = TRAIL_KM if kind == "trail" else REACH_KM
        # a summit a little off the route still counts when the route got up to its height
        if kind != "trail" and np.isfinite(h) and np.isfinite(ele[i]) and abs(ele[i] - h) <= 60:
            reach = REACH_NEAR_KM
        if (kind, name) in seen or dk > reach:
            continue
        if kind == "trail":
            seen.add((kind, name)); out["trails"].append({"name": name, "i": int(i)})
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
    # the nearest summit to the high point, for "near X" when nothing was reached
    if hi is None:
        hi = int(np.nanargmax(np.where(np.isfinite(ele), ele, -1e9)))
    tops = np.array([r for r in rows.tolist() if P["kind"][r] in ("peak", "volcano", "hill", "saddle")], dtype=int)
    if len(tops):
        hr = math.cos(math.radians(float(lat[hi])))
        dd = np.hypot((P["lon"][tops] - lon[hi]) * 111.32 * hr, (P["lat"][tops] - lat[hi]) * 110.57)
        j = int(dd.argmin())
        if dd[j] <= NEAR_KM:
            out["near"] = P["name"][int(tops[j])]
    return out


def name_for(info: dict, days: int, hi: int, top: float) -> str | None:
    """A name from ``describe``'s answer, or None when the map has nothing to go on.

    The summit or pass at (or near) the high point names the hike; a trek is named for its highest
    pass or summit. Otherwise the trail it began on, else the nearest summit ("Near X")."""
    pois = [p for p in info.get("pois", []) if p["kind"] in ("peak", "volcano", "hill", "saddle")]
    best = None
    if pois:
        # the one reached closest to the high point, as long as it's near the top in height too
        near_top = [p for p in pois if p["ele"] >= top - 150 and p["kind"] != "hill"]
        if near_top:
            best = min(near_top, key=lambda p: abs(p["i"] - hi))
        elif days == 1:
            best = max(pois, key=lambda p: (p["kind"] != "hill", p["ele"]))
    trek = [trail_name(t["name"]) for t in info.get("trails", []) if TREKKY.search(t["name"])]
    if days > 1:
        if trek:
            return max(set(trek), key=trek.count)
        if best:
            return ("Trek over " if best["kind"] == "saddle" else "Trek to ") + clean(best["name"])
        return None
    if best:
        return clean(best["name"])
    if info.get("trailhead"):
        return trail_name(info["trailhead"])
    if info.get("near"):
        return "Near " + clean(info["near"])
    return None


def trail_name(name: str) -> str:
    """A hike's name from a trail's: "Colchuck Lake Trailhead" -> "Colchuck Lake", "Lukla - Everest
    Base Camp Trekking Route" -> "Everest Base Camp", "Lakes Trail in Sequoia National Park" -> "Lakes"."""
    name = clean(name)
    parts = [p.strip() for p in re.split(r"\s+[-–—|]\s+|\s*\(", name) if p.strip()]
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
