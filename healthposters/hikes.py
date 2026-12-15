"""Hikes: hiking workouts with GPS, joined into whole hikes and measured.

- **Joining.** Recordings that belong to one hike become one: a recording that starts within
  ``SPLIT_GAP`` of the previous one ending, within ``SPLIT_DIST`` of where it stopped, is the same
  outing (an accidental stop); one that starts within ``TREK_GAP`` and ``TREK_DIST`` of the previous
  finish continues a multi-day trek, as long as the trek had moved on (the last day didn't end back
  where it began: day hikes from the same hotel stay separate). A break longer than ``NEW_DAY``
  starts a new day.
- **Repeats.** Single-day hikes that start and finish within ``SAME_DIST`` of each other and are
  within ``SAME_LEN`` of the same length are the same route.
- **Numbers.** Elevation is smoothed before climbing is added up. "Moving" leaves out stops.
  Climbing rate is feet gained per hour on slopes steeper than 4%; going up and coming down
  count moving time on slopes steeper than +3% and -3%.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .geo import country_name, latlon_country

SPLIT_GAP, SPLIT_DIST = 2 * 3600, 0.3      # seconds, km
TREK_GAP, TREK_DIST = 36 * 3600, 1.0
NEW_DAY = 5 * 3600
SAME_DIST, SAME_LEN = 0.3, 0.15
FT = 3.28084


def _hav(la1, lo1, la2, lo2):
    la1, lo1, la2, lo2 = map(np.radians, (la1, lo1, la2, lo2))
    a = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(np.minimum(1, a)))


def _local_offset(data, t_utc: float) -> float:
    """Seconds to add to a UTC time for the local clock where that day was spent."""
    day = pd.Timestamp(t_utc, unit="s").normalize()
    if "tz" in data.places and not data.places.empty:
        tz = data.country_by_day([day], col="tz").iloc[0]
        if isinstance(tz, str):
            from .clock import tz_offset
            o = tz_offset(tz, day)
            if o is not None:
                return o * 3600
    if len(data.hr_offset):
        o = data.hr_offset.get(day)
        if o is not None and not pd.isna(o):
            return float(o) * 3600
    return 0.0


def _groups(tracks):
    """Join recordings into hikes: [[(track, day), ...], ...]."""
    ts = sorted((t for t in tracks if t.kind == "hiking" and t.t is not None and len(t.t) > 20), key=lambda t: t.t[0])
    out = []
    for tr in ts:
        if out:
            prev, day = out[-1][-1]
            gap = tr.t[0] - prev.t[-1]
            dist = float(_hav(prev.lat[-1], prev.lon[-1], tr.lat[0], tr.lon[0]))
            if 0 <= gap <= SPLIT_GAP and dist <= SPLIT_DIST:
                out[-1].append((tr, day + (gap > NEW_DAY)))
                continue
            # a trek moves on: the last day ended away from where the trek began (a loop back to
            # the hotel followed by another hike from it the next day is two day hikes, not a trek)
            first = out[-1][0][0]
            moved = float(_hav(first.lat[0], first.lon[0], prev.lat[-1], prev.lon[-1])) > TREK_DIST
            if 0 <= gap <= TREK_GAP and dist <= TREK_DIST and moved:
                out[-1].append((tr, day + (gap > NEW_DAY)))
                continue
        out.append([(tr, 0)])
    return out


def _smooth(e):
    s = pd.Series(e, dtype=float).interpolate(limit_direction="both")
    if s.isna().all():
        return np.zeros(len(e))
    return s.rolling(31, center=True, min_periods=1).median().rolling(15, center=True, min_periods=1).mean().to_numpy()


def build(data) -> list[dict]:
    """Every hike, newest first, each with its points and numbers. Cached on the data."""
    cached = data.__dict__.get("_hikes")
    if cached is not None:
        return cached
    hikes = []
    for grp in _groups(data.tracks):
        lat = np.concatenate([t.lat for t, _ in grp]); lon = np.concatenate([t.lon for t, _ in grp])
        ele = np.concatenate([t.ele if t.ele is not None else np.full(len(t.lat), np.nan) for t, _ in grp])
        tt = np.concatenate([t.t for t, _ in grp])
        hr = np.concatenate([t.hr if t.hr is not None and len(t.hr) == len(t.lat) else np.full(len(t.lat), np.nan) for t, _ in grp])
        day = np.concatenate([np.full(len(t.lat), d) for t, d in grp])
        rec = np.concatenate([np.full(len(t.lat), k) for k, (t, _) in enumerate(grp)])
        h = _measure(lat, lon, ele, tt, hr, day, rec)
        if h is None:
            continue
        off = _local_offset(data, tt[0])
        h.update(id=str(int(tt[0])), off=off, start_local=float(tt[0] + off),
                 recs=[{"day": int(d), "a": float(t.t[0] + off), "b": float(t.t[-1] + off)} for t, d in grp],
                 country=latlon_country(float(lat[0]), float(lon[0])))
        h["date"] = pd.Timestamp(h["start_local"], unit="s").strftime("%Y-%m-%d")
        hikes.append(h)
    _repeats(hikes)
    for h in hikes:
        place = country_name(h["country"]) if h["country"] else ""
        kind = f"{h['days']}-day trek" if h["days"] > 1 else "Hike"
        h["default_name"] = kind + (f" in {place}" if place else "")
    hikes.sort(key=lambda h: h["start_local"], reverse=True)
    data.__dict__["_hikes"] = hikes
    return hikes


def _measure(lat, lon, ele, tt, hr, day, rec):
    n = len(lat)
    if n < 20:
        return None
    seg = np.zeros(n)
    seg[1:] = _hav(lat[:-1], lon[:-1], lat[1:], lon[1:])
    seg[1:][seg[1:] > 1.0] = 0           # a GPS jump, not a walk
    d = np.cumsum(seg)
    es = _smooth(ele)
    dt = np.zeros(n); dt[1:] = np.diff(tt)
    same = np.ones(n, dtype=bool); same[0] = False; same[1:] = day[1:] == day[:-1]
    sp = np.where(dt > 0, seg / np.maximum(dt, 1e-9) * 3600, 0)
    moving = same & (dt > 0) & (dt < 300) & (sp > 0.4)
    de = np.zeros(n); de[1:] = np.diff(es); de[~same] = 0
    # slope over about 30 m either side, so a single noisy point doesn't count as a cliff
    a = np.searchsorted(d, d - .03); b = np.clip(np.searchsorted(d, d + .03), 0, n - 1)
    run = (d[b] - d[a]) * 1000
    grade = np.where(run > 5, (es[b] - es[a]) / np.maximum(run, 1e-9), 0)
    up = float(de[de > 0].sum()); down = float(-de[de < 0].sum())
    climb = moving & (grade > .04) & (de > 0)
    asc = moving & (grade > .03); dsc = moving & (grade < -.03)
    mv = float(dt[moving].sum())
    hrv = hr[np.isfinite(hr)]
    hi = int(np.nanargmax(es))
    days = int(day.max()) + 1
    dayidx = [[int(np.flatnonzero(day == k)[0]), int(np.flatnonzero(day == k)[-1])] for k in range(days)]
    bands = {}
    for unit, sizes in (("ft", (1000, 3000, 5000)), ("m", (300, 1000, 1500))):
        for size in sizes:
            k = np.floor((es * FT if unit == "ft" else es) / size).astype(int)
            out = {}
            for band in np.unique(k[climb]):
                m = climb & (k == band)
                out[int(band)] = [float(de[m].sum()), float(dt[m].sum())]
            bands[f"{unit}{size}"] = out
    return {"n": n, "lat": lat, "lon": lon, "es": es, "t": tt, "hr": hr, "day": day, "rec": rec, "d": d,
            "days": days, "dist": float(d[-1]), "up": up, "down": down, "mv": mv, "elapsed": float(tt[-1] - tt[0]),
            "top": float(es[hi]), "hi": hi, "dayidx": dayidx,
            "vam": float(de[climb].sum() / (dt[climb].sum() / 3600)) if dt[climb].sum() > 0 else 0.0,
            "aT": float(dt[asc].sum()), "aUp": float(de[asc & (de > 0)].sum()),
            "dT": float(dt[dsc].sum()), "dDn": float(-de[dsc & (de < 0)].sum()),
            "hrAvg": float(hrv.mean()) if len(hrv) else None, "hrMax": float(hrv.max()) if len(hrv) else None,
            "bands": bands}


def _repeats(hikes):
    """Give single-day hikes of the same route the same ``route`` (the id of its first walk)."""
    parent = {h["id"]: h["id"] for h in hikes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    singles = [h for h in hikes if h["days"] == 1]
    for i, a in enumerate(singles):
        for b in singles[i + 1:]:
            if abs(a["dist"] - b["dist"]) > SAME_LEN * max(a["dist"], b["dist"]):
                continue
            if (_hav(a["lat"][0], a["lon"][0], b["lat"][0], b["lon"][0]) <= SAME_DIST
                    and _hav(a["lat"][-1], a["lon"][-1], b["lat"][-1], b["lon"][-1]) <= SAME_DIST):
                parent[find(a["id"])] = find(b["id"])
    roots = {}
    for h in sorted(hikes, key=lambda h: h["start_local"]):
        r = find(h["id"])
        roots.setdefault(r, h["id"])
        h["route"] = roots[r]
    counts = pd.Series([h["route"] for h in hikes]).value_counts()
    for h in hikes:
        h["repeats"] = int(counts[h["route"]])


# ---------- what the page gets
SUMMARY = ("id", "route", "repeats", "date", "days", "dist", "up", "down", "mv", "elapsed", "top", "vam", "aT", "aUp", "dT", "dDn",
           "hrAvg", "hrMax", "bands", "country", "start_local")


def summary(h, names: dict) -> dict:
    out = {k: h[k] for k in SUMMARY}
    out["name"] = names.get(h["route"]) or h["default_name"]
    out["glyph"] = _glyph(h)
    return out


def _glyph(h, n=60):
    """A small outline of the route: [[x, y], ...] in 0..1."""
    x, y = _xy(h["lat"], h["lon"])
    k = np.unique(np.linspace(0, len(x) - 1, min(n, len(x))).astype(int))
    x, y = x[k], y[k]
    s = max(x.max() - x.min(), y.max() - y.min(), 1e-6)
    return [[round(float((a - x.min()) / s), 3), round(float((b - y.min()) / s), 3)] for a, b in zip(x, y)]


def _xy(lat, lon):
    ref = math.cos(math.radians(float(np.nanmean(lat))))
    return lon * 111.32 * ref, lat * 110.57


def detail(h, names: dict, max_points: int = 2000) -> dict:
    """One hike's points (thinned to ``max_points``, keeping each day's ends) for the map and profile."""
    n = h["n"]
    keep = set(np.linspace(0, n - 1, min(n, max_points)).astype(int).tolist())
    for a, b in h["dayidx"]:
        keep |= {a, b}
    keep.add(h["hi"])
    k = np.array(sorted(keep))
    ref = math.cos(math.radians(round(float(np.nanmean(h["lat"])), 1)))
    t_local = h["t"][k] + h["off"]
    pts = np.column_stack([np.round(h["lon"][k] * 111.32 * ref, 5), np.round(h["lat"][k] * 110.57, 5), np.round(h["es"][k], 1),
                           np.round(t_local), np.where(np.isfinite(h["hr"][k]), np.round(h["hr"][k]), -1),
                           h["day"][k], np.round(h["d"][k], 4)])
    out = summary(h, names)
    out["pts"] = pts.tolist()
    out["camps"] = [f"Night {i + 1}" for i in range(h["days"] - 1)]
    out["recs"] = h["recs"]
    return out
