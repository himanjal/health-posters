"""Where the sun was up: a physical check on where a day was spent.

Apple Watch (watchOS 10+) logs *time in daylight* from its light sensor, with
the moment in UTC. Daylight at a given UTC moment is only possible where the sun
is above the horizon then, which depends on longitude and latitude, not on
anyone's habits. So daylight logged at 02:00 UTC rules out Europe and the
Americas, and daylight at 14:00 UTC in December rules out India.

A country passes for a record if the sun was up (or nearly: civil twilight)
somewhere along its border at some point during the record.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

TWILIGHT = -6.0      # sun elevation (degrees) below which outdoor light can't be daylight


def elevation(t_min: np.ndarray, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Solar elevation in degrees at UTC times ``t_min`` (minutes since 1970-01-01), broadcast
    against ``lat``/``lon`` (degrees). NOAA's approximation, good to a fraction of a degree."""
    t = np.asarray(t_min, dtype=float)
    d64 = (t * 60).astype("int64").astype("datetime64[s]")
    doy = (d64 - d64.astype("datetime64[Y]")).astype("int64") / 86400.0      # days since 1 Jan, with fraction
    g = 2 * np.pi / 365.0 * (doy - 0.5)
    eqt = 229.18 * (0.000075 + 0.001868 * np.cos(g) - 0.032077 * np.sin(g) - 0.014615 * np.cos(2 * g) - 0.040849 * np.sin(2 * g))
    decl = (0.006918 - 0.399912 * np.cos(g) + 0.070257 * np.sin(g) - 0.006758 * np.cos(2 * g) + 0.000907 * np.sin(2 * g)
            - 0.002697 * np.cos(3 * g) + 0.00148 * np.sin(3 * g))
    mins = np.mod(t, 1440.0)
    tst = mins + eqt + 4 * np.asarray(lon, dtype=float)
    ha = np.radians(tst / 4 - 180)
    la = np.radians(np.asarray(lat, dtype=float))
    cz = np.sin(la) * np.sin(decl) + np.cos(la) * np.cos(decl) * np.cos(ha)
    return 90 - np.degrees(np.arccos(np.clip(cz, -1, 1)))


@lru_cache(maxsize=None)
def country_points(cc: str, n: int = 90) -> tuple[np.ndarray, np.ndarray]:
    """Points along a country's borders (its far east, west, north and south included)."""
    from .geo import _borders
    xs, ys = [], []
    for c, hole, x, y, *_ in _borders():
        if c == cc and not hole:
            xs.append(x); ys.append(y)
    if not xs:
        return np.array([]), np.array([])
    x, y = np.concatenate(xs), np.concatenate(ys)
    keep = set(np.linspace(0, len(x) - 1, min(n, len(x))).astype(int))
    keep |= {int(np.argmin(x)), int(np.argmax(x)), int(np.argmin(y)), int(np.argmax(y))}
    k = np.array(sorted(keep))
    return y[k], x[k]


def possible(t0: np.ndarray, t1: np.ndarray, cc: str) -> np.ndarray:
    """For each daylight record [t0, t1] (UTC minutes since 1970), could the sun have been up
    somewhere in country ``cc`` during it? (True when the country is unknown to the borders file.)"""
    t0 = np.asarray(t0, dtype=float)
    t1 = np.maximum(np.asarray(t1, dtype=float), t0)
    lat, lon = country_points(cc)
    if not len(lat) or not len(t0):
        return np.ones(len(t0), dtype=bool)
    ts = np.stack([t0, (t0 + t1) / 2, t1], axis=1)                  # records x 3
    el = elevation(ts[:, :, None], lat[None, None, :], lon[None, None, :])
    return el.max(axis=(1, 2)) > TWILIGHT


def fits_days(t0: np.ndarray, t1: np.ndarray, day: np.ndarray, cc: str, allow: int = 1) -> bool:
    """Could all these days have been spent in ``cc``? Each day must have one place in the
    country where the sun was up for every daylight record of that day (people don't cross
    a continent in a day; a whole country, Alaska to Hawaii, would fit anything). ``allow``
    days may fail (travel days)."""
    lat, lon = country_points(cc)
    if not len(lat) or not len(t0):
        return True
    t1 = np.maximum(t1, t0)
    ts = np.stack([t0, (t0 + t1) / 2, t1], axis=1)
    up = elevation(ts[:, :, None], lat[None, None, :], lon[None, None, :]).max(axis=1) > TWILIGHT   # records x points
    bad = 0
    for d in np.unique(day):
        if not up[day == d].all(axis=0).any():
            bad += 1
            if bad > allow:
                return False
    return True
