"""Offline geography helpers: time zone -> country, coordinates -> country, regions.

Uses the IANA ``zone.tab`` and ``iso3166.tab`` files bundled in ``data/`` (public
domain). Coordinates are matched to the nearest zone's principal city, which is
approximate near borders; if the optional ``reverse_geocoder`` package is
installed it is used instead.
"""
from __future__ import annotations

import math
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


def tz_country(tz: str | None) -> str | None:
    if not tz:
        return None
    return _tables()[0].get(tz)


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


def latlon_countries(points: list[tuple[float, float]]) -> list[str | None]:
    """Countries for coordinates, using the offline ``reverse_geocoder`` package
    (GeoNames cities). Returns all ``None`` if it isn't installed: guessing from
    time-zone cities alone puts Seattle in Canada, so we don't."""
    if not points:
        return []
    try:
        import reverse_geocoder as rg  # type: ignore
    except Exception:
        return [None] * len(points)
    try:
        res = rg.search(points, mode=1, verbose=False)
    except TypeError:  # older versions have no verbose flag
        res = rg.search(points, mode=1)
    return [r.get("cc") for r in res]


def have_geocoder() -> bool:
    try:
        import reverse_geocoder  # type: ignore  # noqa: F401
        return True
    except Exception:
        return False
