"""Offline geography helpers: time zone -> country, coordinates -> country, regions.

Uses the IANA ``zone.tab`` and ``iso3166.tab`` files bundled in ``data/`` (public
domain). Coordinates are matched against bundled country borders (Natural Earth
1:50m, public domain), accurate to a few km at borders.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache
from importlib import resources

import numpy as np

REGION_COLORS = {
    "Americas": "#2F6B5A",
    "Europe": "#D2572B",
    "South Asia": "#D9A12B",
    "East & Southeast Asia": "#3B73A8",
    "Middle East & Africa": "#8A5A97",
    "Oceania": "#B0476B",
    "Unknown": "#C4BCAD",
}
SOUTH_ASIA = {"IN", "NP", "PK", "BD", "LK", "BT", "MV", "AF"}
EAST_SE_ASIA = {"TH", "ID", "MY", "VN", "PH", "SG", "KH", "LA", "MM", "BN", "TL", "CN", "JP", "KR", "KP", "TW", "HK", "MO", "MN"}
OCEANIA = {"AU", "NZ", "FJ", "PG", "NC", "PF", "WS", "TO", "VU", "SB"}
EUROPE_EXTRA = {"TR", "CY", "GE", "AM", "AZ", "RU"}
# Places that share another country's zone (data limitation, see README).
SHORT_NAMES = {"GB": "UK", "US": "USA", "AE": "UAE", "CZ": "Czechia", "KR": "South Korea", "RU": "Russia"}


def _read(name: str) -> list[list[str]]:
    txt = resources.files("healthposters.data").joinpath(name).read_text(encoding="utf-8")
    return [l.split("\t") for l in txt.splitlines() if l and not l.startswith("#")]


@lru_cache(None)
def _tables():
    zones = {}
    coords = []
    for row in _read("zone.tab"):
        cc, coord, tz = row[0], row[1], row[2]
        zones[tz] = cc
        coords.append((cc, tz, *_parse_iso6709(coord)))
    names = {r[0]: r[1] for r in _read("iso3166.tab")}
    # common aliases missing from zone.tab
    zones.update({"Asia/Calcutta": "IN", "Asia/Katmandu": "NP", "Asia/Saigon": "VN", "Asia/Rangoon": "MM",
                  "America/Buenos_Aires": "AR", "Europe/Kiev": "UA", "US/Pacific": "US", "US/Eastern": "US",
                  "US/Central": "US", "US/Mountain": "US", "Etc/UTC": None, "UTC": None, "GMT": None})
    return zones, names, coords


def _parse_iso6709(s: str) -> tuple[float, float]:
    # e.g. +4043-07400 or +404251-0740023
    i = max(s.rfind("+"), s.rfind("-"))
    la, lo = s[:i], s[i:]

    def conv(v, deg_digits):
        sign = -1 if v[0] == "-" else 1
        v = v[1:]
        d = int(v[:deg_digits]); m = int(v[deg_digits:deg_digits + 2]); sec = int(v[deg_digits + 2:] or 0)
        return sign * (d + m / 60 + sec / 3600)
    return conv(la, 2), conv(lo, 3)


_FIXED = re.compile(r"^(?:GMT|UTC)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$")


def tz_fixed_offset(tz: str | None) -> float | None:
    """'GMT+0530', 'UTC+5:30', '+05:30', 'GMT-3' -> hours east of UTC; None if not a fixed offset."""
    if not tz:
        return None
    m = _FIXED.match(tz.strip().upper())
    if not m:
        return None
    h = int(m.group(2)) + int(m.group(3) or 0) / 60
    return h if m.group(1) == "+" else -h


def tzinfo_for(tz: str | None):
    """A tzinfo for an IANA name or a fixed offset, or None."""
    if not tz:
        return None
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(tz.strip())
    except Exception:
        pass
    o = tz_fixed_offset(tz)
    if o is None:
        return None
    from datetime import timedelta, timezone
    return timezone(timedelta(minutes=round(o * 60)))


def _tz_bytes(tz: str) -> bytes | None:
    """The compiled zone file, from the tzdata package or the system database."""
    import os
    try:
        import tzdata  # type: ignore
        p = resources.files("tzdata.zoneinfo").joinpath(*tz.split("/"))
        if p.is_file():
            return p.read_bytes()
    except Exception:
        pass
    for root in ("/usr/share/zoneinfo", "/usr/lib/zoneinfo", "/usr/share/lib/zoneinfo"):
        f = os.path.join(root, tz)
        if os.path.isfile(f):
            try:
                with open(f, "rb") as fh:
                    return fh.read()
            except OSError:
                pass
    return None


@lru_cache(None)
def _alias_country(tz: str) -> str | None:
    """Country of an old or alias zone name (e.g. Asia/Ujung_Pandang), found by
    matching its zone file against the zones of every country."""
    b = _tz_bytes(tz)
    if not b:
        return None
    hits = {cc for z, cc in _tables()[0].items() if cc and _tz_bytes(z) == b}
    return hits.pop() if len(hits) == 1 else None


def tz_country(tz: str | None) -> str | None:
    if not tz:
        return None
    tz = tz.strip()
    cc = _tables()[0].get(tz)
    if cc is None and tz not in _tables()[0] and "/" in tz and not tz.startswith("Etc/"):
        cc = _alias_country(tz)
    return cc


def country_name(cc: str | None) -> str:
    if not cc:
        return "Not recorded"
    if cc in SHORT_NAMES:
        return SHORT_NAMES[cc]
    n = _tables()[1].get(cc, cc)
    return n.split(" (")[0]


def region(cc: str | None) -> str:
    if not cc:
        return "Unknown"
    if cc in SOUTH_ASIA:
        return "South Asia"
    if cc in EAST_SE_ASIA:
        return "East & Southeast Asia"
    if cc in OCEANIA:
        return "Oceania"
    if cc in EUROPE_EXTRA:
        return "Europe"
    tz = next((z for z, c in _tables()[0].items() if c == cc), "")
    if tz.startswith("America/") or tz.startswith("Atlantic/Bermuda"):
        return "Americas"
    if tz.startswith("Europe/") or tz.startswith("Atlantic/"):
        return "Europe"
    if tz.startswith("Pacific/") or tz.startswith("Australia/"):
        return "Oceania"
    return "Middle East & Africa"


@lru_cache(None)
def _borders():
    """Country borders (Natural Earth 1:50m, public domain), as numpy rings with bounding boxes."""
    import gzip
    import json
    raw = resources.files("healthposters.data").joinpath("countries.json.gz").read_bytes()
    rings = []
    for cc, parts in json.loads(gzip.decompress(raw)):
        for hole, flat in parts:
            a = np.asarray(flat, dtype=float).reshape(-1, 2) / 100.0
            rings.append((cc, bool(hole), a[:, 0], a[:, 1], a[:, 0].min(), a[:, 0].max(), a[:, 1].min(), a[:, 1].max()))
    return rings


def _inside(x, y, xs, ys) -> bool:
    x0, y0, x1, y1 = xs, ys, np.roll(xs, -1), np.roll(ys, -1)
    cross = (y0 > y) != (y1 > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
    return bool(np.count_nonzero(cross & (x < xi)) % 2)


def latlon_country(lat: float, lon: float, near_km: float = 30.0) -> str | None:
    """Country containing a point, from bundled borders. A point just off the coast
    (a harbour, a beach, GPS drift) goes to the nearest country within ``near_km``."""
    if not (np.isfinite(lat) and np.isfinite(lon)) or (abs(lat) < 1e-6 and abs(lon) < 1e-6):
        return None
    hits = {}
    for cc, hole, xs, ys, x0, x1, y0, y1 in _borders():
        if x0 <= lon <= x1 and y0 <= lat <= y1 and _inside(lon, lat, xs, ys):
            hits[cc] = hits.get(cc, 0) + (-1 if hole else 1)
    inside = [cc for cc, n in hits.items() if n > 0]
    if inside:
        return inside[0]
    pad = near_km / 111.0
    best, best_d = None, near_km
    k = max(math.cos(math.radians(lat)), 0.05)
    for cc, hole, xs, ys, x0, x1, y0, y1 in _borders():
        if hole or not (x0 - pad / k <= lon <= x1 + pad / k and y0 - pad <= lat <= y1 + pad):
            continue
        d = float(np.min(np.hypot((xs - lon) * k, ys - lat))) * 111.0
        if d < best_d:
            best, best_d = cc, d
    return best


def latlon_countries(points: list[tuple[float, float]]) -> list[str | None]:
    """Countries for coordinates, from bundled country borders (works offline, no extra packages)."""
    cache: dict[tuple[float, float], str | None] = {}
    out = []
    for la, lo in points:
        key = (round(float(la), 3), round(float(lo), 3))
        if key not in cache:
            cache[key] = latlon_country(*key)
        out.append(cache[key])
    return out


def have_geocoder() -> bool:
    """Kept for compatibility: country borders are bundled, so coordinates always resolve."""
    return True
