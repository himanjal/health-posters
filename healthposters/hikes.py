"""Hikes: hiking workouts with GPS, joined into whole hikes and measured.

- **Joining.** Recordings that belong to one hike become one: a recording that starts within
  ``SPLIT_GAP`` of the previous one ending, within ``SPLIT_DIST`` of where it stopped, is the same
  outing (an accidental stop); one that starts within ``TREK_GAP`` and ``TREK_DIST`` of the previous
  finish continues a multi-day trek, as long as the trek had moved on (the last day didn't end back
  where it began: day hikes from the same hotel stay separate). A trek can also go on after a
  **transfer** (a bus or a jeep, up to ``TRANSFER_DIST`` away): the day before ended away from where
  it began and the next recording also goes from one place to another.
- **Days.** A new day starts at a break of over ``NIGHT_LONG``, or of over ``NIGHT_SHORT`` that runs
  past 4am local time, whether between recordings or inside one (a workout paused for the night).
- **Elevation.** Altitude sometimes jumps when a recording is paused and resumed, or reads 0 for a
  while. Jumps a walker couldn't make are found; a stretch that leaves and comes back to the same
  height is dropped and filled in, and a step that stays is lined up with the longer side.
- **Repeats.** Day hikes from the same trailhead (``SAME_DIST``) where the shorter keeps to the
  longer one's trail are the same hike walked again, even when one went further (see ``_repeats``).
- **Numbers.** Elevation is smoothed before climbing is added up. "Moving" leaves out stops.
  Climbing rate is feet gained per hour on slopes steeper than 4%; going up and coming down
  count moving time on slopes steeper than +3% and -3%.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import poi
from .geo import country_name, latlon_country
from .geo import region as geo_region

SPLIT_GAP, SPLIT_DIST = 2 * 3600, 0.3      # seconds, km
TREK_GAP, TREK_DIST = 36 * 3600, 1.0
TRANSFER_DIST = 60.0
TREK_RIDE_DIST, TREK_REST_GAP = 150.0, 48 * 3600   # rides and rest days once a trek is under way
GAP_KM = 0.25                                       # two points this far apart: the recording was paused
NIGHT_SHORT, NIGHT_LONG = 2 * 3600, 6 * 3600
DEADBAND = 1.0                              # metres: smaller wobbles of the smoothed elevation aren't climbing
JUMP = 25.0                                 # metres of height between two points, beyond the distance walked
SAME_DIST, SAME_PATH, SAME_SHARE, SAME_MIN = 0.3, 0.075, 0.85, 0.5   # km, km, share of the path, share of the length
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


def rec_id(tr) -> str:
    """A recording's id: its start, in whole seconds since 1970 (a hike's id is its first recording's)."""
    return str(int(tr.t[0]))


def _groups(tracks, off=lambda t: 0.0, forced: dict | None = None):
    """Join recordings into hikes: [([track, ...], [came_by_transfer, ...]), ...]. ``off`` gives the
    local clock's offset from UTC at a moment, in seconds. ``forced`` maps a recording's id to "join"
    (join it to the recording before, whatever the rules say) or "split" (start a hike with it)."""
    forced = forced or {}
    ts = sorted((t for t in tracks if t.kind == "hiking" and t.t is not None and len(t.t) > 20), key=lambda t: t.t[0])
    out = []                                   # [grp, links, kept]: kept marks joins the person asked for

    def far(t1, i, t2, j):
        return float(_hav(t1.lat[i], t1.lon[i], t2.lat[j], t2.lon[j]))

    def night(t0, t1):
        o = off(t0)
        return t1 - t0 > NIGHT_LONG or (t1 - t0 > NIGHT_SHORT and (t1 + o - 4 * 3600) // 86400 != (t0 + o - 4 * 3600) // 86400)
    for n, tr in enumerate(ts):
        want = forced.get(rec_id(tr))
        if out and want == "join":
            grp, links, kept = out[-1]
            grp.append(tr); links.append(far(grp[-2], -1, tr, 0) > TREK_DIST); kept.append(True)
            continue
        if out and want != "split":
            grp, links, kept = out[-1]
            prev = grp[-1]
            gap = tr.t[0] - prev.t[-1]
            dist = far(prev, -1, tr, 0)
            if 0 <= gap <= SPLIT_GAP and dist <= SPLIT_DIST:
                grp.append(tr); links.append(False); kept.append(False)
                continue
            # a trek moves on: the last day ended away from where the trek began (a loop back to
            # the hotel followed by another hike from it the next day is two day hikes, not a trek)
            moved = far(grp[0], 0, prev, -1) > TREK_DIST
            if 0 <= gap <= TREK_GAP and dist <= TREK_DIST and moved:
                grp.append(tr); links.append(False); kept.append(False)
                continue
            if night(prev.t[-1], tr.t[0]) and dist > TREK_DIST and moved:
                one_way = far(tr, 0, tr, -1) > TREK_DIST
                if _slept_out(grp, links, off):
                    # an established trek (it has walked on from where it slept) goes on after a ride of
                    # up to TREK_RIDE_DIST when the walking starts again the next day, whatever its shape
                    # (a loop from the new place); after a rest day, only with a walk to somewhere else
                    # or a loop the trek carries on from
                    nxt = ts[n + 1] if n + 1 < len(ts) else None
                    goes_on = (nxt is not None and far(tr, -1, nxt, 0) <= TREK_DIST
                               and night(tr.t[-1], nxt.t[0]) and nxt.t[0] - tr.t[-1] <= TREK_GAP)
                    next_day = gap <= 24 * 3600            # walking again the morning after the ride
                    if dist <= TREK_RIDE_DIST and (next_day or (gap <= TREK_REST_GAP and (one_way or goes_on))):
                        grp.append(tr); links.append(True); kept.append(False)
                        continue
                else:
                    # a transfer: from a day that went from one place to another, to a recording that
                    # does too (day hikes are mostly loops)
                    day_start = next(t for t in grp if t.t[-1] >= prev.t[-1] - 20 * 3600)
                    if gap <= TREK_GAP and dist <= TRANSFER_DIST and far(day_start, 0, prev, -1) > TREK_DIST and one_way:
                        grp.append(tr); links.append(True); kept.append(False)
                        continue
        out.append(([tr], [False], [False]))
    # a transfer only joins a real trek: one with a night out that walked on from where it slept
    # (else a road trip of one-way day hikes would become a trek)
    final = []
    for grp, links, kept in out:
        if not any(lk and not kp for lk, kp in zip(links, kept)) or _slept_out(grp, links, off):
            final.append((grp, links))
            continue
        final.append(([grp[0]], [False]))       # split at each ride it found itself
        for tr, lk, kp in zip(grp[1:], links[1:], kept[1:]):
            if lk and not kp:
                final.append(([tr], [False]))
            else:
                final[-1][0].append(tr); final[-1][1].append(lk)
    return final


def _slept_out(grp, links, off):
    """Is there a night between two stretches of walking that were not joined by a ride?"""
    def night(t0, t1):
        o = off(t0)
        return t1 - t0 > NIGHT_LONG or (t1 - t0 > NIGHT_SHORT and (t1 + o - 4 * 3600) // 86400 != (t0 + o - 4 * 3600) // 86400)
    for k, tr in enumerate(grp):
        if any(night(a, b) for a, b in zip(tr.t[:-1][np.diff(tr.t) > NIGHT_SHORT], tr.t[1:][np.diff(tr.t) > NIGHT_SHORT])):
            return True
        if k and not links[k] and night(grp[k - 1].t[-1], tr.t[0]):
            return True
    return False


def _days(tt, off):
    """Day of the hike for each point: a new day after a night's break."""
    day = np.zeros(len(tt), dtype=int)
    if len(tt) > 1:
        gap = np.diff(tt)
        ld = np.floor((tt + off - 4 * 3600) / 86400)
        day[1:] = np.cumsum((gap > NIGHT_LONG) | ((gap > NIGHT_SHORT) & (np.diff(ld) != 0)))
    return day


def _despike(e, seg_km):
    """Remove altitude a walker couldn't have: see the module notes."""
    e = np.asarray(e, dtype=float).copy()
    if np.isfinite(e).sum() < 10:
        return e
    if abs(np.nanmedian(e)) > 50:
        e[e == 0] = np.nan                      # a reading of exactly 0 well above the sea
    along = np.cumsum(np.r_[0, seg_km[1:]]) * 1000
    for _ in range(60):
        v = np.flatnonzero(np.isfinite(e))
        if len(v) < 10:
            break
        ev, cv = e[v], along[v]
        brk = np.flatnonzero(np.abs(np.diff(ev)) > JUMP + np.diff(cv)) + 1
        if not len(brk):
            break
        bounds = np.r_[0, brk, len(v)]
        changed = False
        for k in range(len(bounds) - 1):
            ra, rb = bounds[k], bounds[k + 1]
            if cv[rb - 1] - cv[ra] >= 1000 or rb - ra >= 0.25 * len(v):
                continue                        # a long stretch is the real thing
            inner = 0 < k < len(bounds) - 2
            if not inner or abs(ev[ra - 1] - ev[rb]) <= JUMP + cv[rb] - cv[ra - 1]:
                e[v[ra:rb]] = np.nan            # it left and came back (or sits at an end): drop it
                changed = True
        if not changed:                         # a step that stays: line up the shorter side
            j = brk[0]
            step = ev[j] - ev[j - 1]
            if j < len(v) - j:
                e[v[:j]] += step
            else:
                e[v[j:]] -= step
    return pd.Series(e).interpolate(limit_direction="both").to_numpy()


def _smooth(e, d_km, step=5.0, win=40.0):
    """Elevation smoothed over distance walked (``win`` metres), not over a number of points: points
    logged while standing still are averaged together instead of adding up their noise."""
    s = pd.Series(e, dtype=float).interpolate(limit_direction="both")
    if s.isna().all():
        return np.zeros(len(e))
    m = (np.asarray(d_km, dtype=float) - float(d_km[0])) * 1000
    g = np.floor(m / step).astype(int); nb = int(g.max()) + 1
    cnt = np.bincount(g, minlength=nb); tot = np.bincount(g, weights=s.to_numpy(), minlength=nb)
    grid = pd.Series(np.where(cnt > 0, tot / np.maximum(cnt, 1), np.nan)).interpolate(limit_direction="both")
    k = max(1, int(win / step)) | 1
    grid = grid.rolling(k, center=True, min_periods=1).median().rolling(k, center=True, min_periods=1).mean()
    return np.interp(m, (np.arange(nb) + .5) * step, grid.to_numpy())


def _deadband(e, width=DEADBAND):
    """Follow the elevation only once it has moved ``width`` metres: wobbles smaller than that are not
    climbs. Its ups and downs are what's added up as climbing."""
    out = np.empty(len(e)); r = float(e[0]) if len(e) else 0.0; h = width / 2
    for i, x in enumerate(np.asarray(e, dtype=float)):
        if x > r + h:
            r = x - h
        elif x < r - h:
            r = x + h
        out[i] = r
    return out


def build(data, forced: dict | None = None, progress=None) -> list[dict]:
    """Every hike, newest first, each with its points and numbers. ``forced``: joins and splits the
    person chose (see ``_groups``). Cached on the data. ``progress(stage, done, total)`` hears how far it got."""
    say = progress or (lambda *a: None)
    key = tuple(sorted((forced or {}).items()))
    cached = data.__dict__.get("_hikes")
    if cached is not None and cached[0] == key:
        return cached[1]
    hikes = []
    groups = _groups(data.tracks, lambda t: _local_offset(data, t), forced)
    for k, (grp, links) in enumerate(groups):
        say("measure", k, len(groups))
        lat = np.concatenate([t.lat for t in grp]); lon = np.concatenate([t.lon for t in grp])
        ele = np.concatenate([t.ele if t.ele is not None else np.full(len(t.lat), np.nan) for t in grp])
        tt = np.concatenate([t.t for t in grp])
        hr = np.concatenate([t.hr if t.hr is not None and len(t.hr) == len(t.lat) else np.full(len(t.lat), np.nan) for t in grp])
        rec = np.concatenate([np.full(len(t.lat), k) for k, t in enumerate(grp)])
        first = np.r_[0, np.cumsum([len(t.lat) for t in grp])[:-1]]
        link = np.zeros(len(lat), dtype=bool); link[first[np.array(links, dtype=bool)]] = True
        off = _local_offset(data, tt[0])
        day = _days(tt, off)
        h = _measure(lat, lon, ele, tt, hr, day, rec, link, np.array([getattr(t, "device_climb_m", np.nan) for t in grp], dtype=float))
        if h is None:
            continue
        h.update(id=str(int(tt[0])), off=off, start_local=float(tt[0] + off),
                 recs=[{"day": int(day[i]), "a": float(t.t[0] + off), "b": float(t.t[-1] + off), "transfer": bool(lk), "id": rec_id(t)}
                       for t, i, lk in zip(grp, first, links)],
                 country=latlon_country(float(lat[0]), float(lon[0])))
        h["date"] = pd.Timestamp(h["start_local"], unit="s").strftime("%Y-%m-%d")
        hikes.append(h)
    _repeats(hikes)
    for k, h in enumerate(hikes):
        say("place", k, len(hikes))
        place = country_name(h["country"]) if h["country"] else ""
        info = poi.describe(h["lat"], h["lon"], h["es"], h["hi"], h["days"] > 1)
        info["parks"] = list(dict.fromkeys(poi.short_park(p) for p in info["parks"]))
        h["place"] = {"country": place, "region": info["region"], "parks": info["parks"][:3],
                      "trailhead": poi.clean(info["trailhead"]) if info["trailhead"] else None}
        h["pois"] = info["pois"]
        h["place"]["route"] = info["route"]
        h["region"] = geo_region(h["country"]) if h["country"] else "Unknown"
        # each day's high point: [local time there, height]
        h["dayTops"] = []
        for a, b in h["dayidx"]:
            j = a + int(np.nanargmax(h["es"][a:b + 1]))
            h["dayTops"].append([round(float(h["t"][j] + h["off"])), round(float(h["es"][j]), 1)])
        h["default_name"] = poi.name_for(info, h["days"], h["hi"], h["top"], h["d"]) or poi.place_name(info, place)
    # the same hike walked again has one name: the one its longest walk earned
    by_route = {}
    for h in hikes:
        by_route.setdefault(h["route"], []).append(h)
    for hs in by_route.values():
        if len(hs) > 1:
            ref = max(hs, key=lambda h: h["dist"])["default_name"]
            for h in hs:
                h["default_name"] = ref
    hikes.sort(key=lambda h: h["start_local"], reverse=True)
    say("done", len(hikes), len(hikes))
    data.__dict__["_hikes"] = (key, hikes)
    return hikes


def _measure(lat, lon, ele, tt, hr, day, rec, link=None, device=None):
    """``device``: the watch's own climb for each recording (NaN where it saved none)."""
    n = len(lat)
    if n < 20:
        return None
    link = np.zeros(n, dtype=bool) if link is None else link
    seg = np.zeros(n)
    seg[1:] = _hav(lat[:-1], lon[:-1], lat[1:], lon[1:])
    tr_km = [float(seg[i]) for i in np.flatnonzero(link)]
    gap = (seg > GAP_KM) & ~link         # paused: no points for a stretch (drawn dashed)
    seg[1:][seg[1:] > 1.0] = 0           # a GPS jump, not a walk
    seg[link] = 0                        # a ride between two days
    d = np.cumsum(seg)
    # each stretch between transfers is cleaned and smoothed on its own: heights jump across a ride
    es = np.empty(n); ec = np.empty(n)
    cuts = np.r_[0, np.flatnonzero(link), n]
    for a, b in zip(cuts[:-1], cuts[1:]):
        es[a:b] = _smooth(_despike(ele[a:b], seg[a:b]), d[a:b])
        ec[a:b] = _deadband(es[a:b])
    dt = np.zeros(n); dt[1:] = np.diff(tt)
    same = np.ones(n, dtype=bool); same[0] = False; same[1:] = day[1:] == day[:-1]; same &= ~link
    sp = np.where(dt > 0, seg / np.maximum(dt, 1e-9) * 3600, 0)
    moving = same & (dt > 0) & (dt < 300) & (sp > 0.4)
    de = np.zeros(n); de[1:] = np.diff(ec); de[~same] = 0      # climbing counts from the dead-banded line
    # the watch's barometer measures climbing better than GPS altitude: where it saved a figure for a
    # recording, that is the climb, spread along the way like the climb worked out from the route; the
    # descent keeps the recording's net change of height
    from_watch = 0
    if device is not None:
        for k, target in enumerate(device):
            m = rec == k
            up_k = de[m & (de > 0)].sum(); dn_k = -de[m & (de < 0)].sum()
            if not np.isfinite(target):
                continue
            from_watch += 1
            if up_k <= 0:
                continue                  # nothing on the route to spread it along
            want_dn = max(0.0, target - (up_k - dn_k))
            de[m & (de > 0)] *= target / up_k
            if dn_k > 0:
                de[m & (de < 0)] *= want_dn / dn_k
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
            "top": float(es[hi]), "hi": hi, "dayidx": dayidx, "transfers": [[int(i), km] for i, km in zip(np.flatnonzero(link), tr_km)],
            "gaps": np.flatnonzero(gap).tolist(), "climb_from": ("watch" if device is not None and from_watch == len(device) else "mixed" if from_watch else "gps"), "cu": np.cumsum(np.clip(de, 0, None)), "cd": np.cumsum(np.clip(-de, 0, None)),
            "vam": float(de[climb].sum() / (dt[climb].sum() / 3600)) if dt[climb].sum() > 0 else 0.0,
            "aT": float(dt[asc].sum()), "aUp": float(de[asc & (de > 0)].sum()),
            "dT": float(dt[dsc].sum()), "dDn": float(-de[dsc & (de < 0)].sum()),
            "hrAvg": float(hrv.mean()) if len(hrv) else None, "hrMax": float(hrv.max()) if len(hrv) else None,
            "bands": bands}


def _on_path(a, b, tol=SAME_PATH) -> float:
    """The share of hike ``a``'s path that runs within ``tol`` km of hike ``b``'s path."""
    ref = math.cos(math.radians(float(a["lat"][0])))
    ka = np.linspace(0, a["n"] - 1, min(a["n"], 300)).astype(int)
    kb = np.linspace(0, b["n"] - 1, min(b["n"], 4000)).astype(int)
    A = np.c_[a["lon"][ka] * 111.32 * ref, a["lat"][ka] * 110.57]
    B = np.c_[b["lon"][kb] * 111.32 * ref, b["lat"][kb] * 110.57]
    near = np.full(len(A), np.inf)
    for i in range(0, len(B), 1000):         # in blocks, to keep the distance table small
        near = np.minimum(near, np.sqrt(((A[:, None, :] - B[None, i:i + 1000, :]) ** 2).sum(-1)).min(1))
    return float((near <= tol).mean())


def _repeats(hikes):
    """Give day hikes that are the same hike the same ``route`` (the id of its first walk): they start
    within ``SAME_DIST`` of each other, and the shorter one keeps to the longer one's trail (at least
    ``SAME_SHARE`` of it within ``SAME_PATH``), so going further one time still counts, and a different
    trail from the same trailhead doesn't. Each group is built around its longest walk, so a short
    stroll up a shared approach can't chain two different trails together."""
    singles = sorted((h for h in hikes if h["days"] == 1), key=lambda h: -h["dist"])
    groups = []                              # [longest walk, members]
    for h in singles:
        for g in groups:
            ref = g[0]
            if (_hav(ref["lat"][0], ref["lon"][0], h["lat"][0], h["lon"][0]) <= SAME_DIST
                    and h["dist"] >= SAME_MIN * ref["dist"] and _on_path(h, ref) >= SAME_SHARE):
                g[1].append(h)
                break
        else:
            groups.append([h, [h]])
    for h in hikes:
        if h["days"] > 1:
            groups.append([h, [h]])
    for _, members in groups:
        first = min(members, key=lambda h: h["start_local"])["id"]
        for h in members:
            h["route"], h["repeats"] = first, len(members)


# ---------- what the page gets
SUMMARY = ("id", "route", "repeats", "date", "days", "dist", "up", "down", "mv", "elapsed", "top", "vam", "aT", "aUp", "dT", "dDn",
           "hrAvg", "hrMax", "bands", "country", "start_local", "climb_from", "place", "region", "dayTops")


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


def detail(h, names: dict, max_points: int = 5000) -> dict:
    """One hike's points (thinned to ``max_points``, keeping each day's ends) for the map and profile."""
    n = h["n"]
    keep = set(np.linspace(0, n - 1, min(n, max_points)).astype(int).tolist())
    for a, b in h["dayidx"]:
        keep |= {a, b}
    for i, _ in h["transfers"]:
        keep |= {i - 1, i}
    for i in h["gaps"][:300]:
        keep |= {i - 1, i}
    keep.add(h["hi"])
    k = np.array(sorted(keep))
    ref = math.cos(math.radians(round(float(np.nanmean(h["lat"])), 1)))
    t_local = h["t"][k] + h["off"]
    pts = np.column_stack([np.round(h["lon"][k] * 111.32 * ref, 5), np.round(h["lat"][k] * 110.57, 5), np.round(h["es"][k], 1),
                           np.round(t_local), np.where(np.isfinite(h["hr"][k]), np.round(h["hr"][k]), -1),
                           h["day"][k], np.round(h["d"][k], 4), np.round(h["cu"][k], 1), np.round(h["cd"][k], 1)])
    out = summary(h, names)
    out["pts"] = pts.tolist()
    out["camps"] = [f"Night {i + 1}" for i in range(h["days"] - 1)]
    pos = {int(v): j for j, v in enumerate(k)}
    out["transfers"] = [{"i": pos[i], "km": round(km, 2)} for i, km in h["transfers"]]
    out["gaps"] = [pos[i] for i in h["gaps"][:300]]
    out["recs"] = [dict(r) for r in h["recs"]]
    # summits and passes on the way, each at its nearest kept point
    kk = np.asarray(k)
    out["pois"] = [{"kind": p["kind"], "name": poi.clean(p["name"]), "ele": round(p["ele"], 1),
                    "i": int(np.clip(np.searchsorted(kk, p["i"]), 0, len(kk) - 1))} for p in h.get("pois", [])[:40]]
    return out
