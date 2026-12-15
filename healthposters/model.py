"""Canonical data model shared by every loader and poster.

Loaders (Apple Health, Garmin) turn an export into a :class:`HealthData`.
Posters only ever read a ``HealthData``, so adding a new data source means
writing one loader, and adding a new poster means writing one module.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd

# Columns a loader may fill in ``HealthData.daily`` (indexed by local date).
DAILY_COLUMNS = {
    "steps": "Steps",
    "distance_km": "Walking + running distance (km)",
    "flights": "Flights climbed",
    "active_kcal": "Active energy (kcal)",
    "rhr": "Resting heart rate (bpm)",
    "hrv": "Heart rate variability (ms)",
    "vo2": "VO2 max (mL/kg/min)",
    "walk_speed_kmh": "Walking speed (km/h)",
    "weight_kg": "Body weight (kg)",
}


@dataclass
class Track:
    """One GPS-recorded activity."""
    id: str
    start: datetime
    kind: str                      # e.g. "hiking", "walking", "running", "cycling", "other"
    lat: np.ndarray
    lon: np.ndarray
    ele: np.ndarray | None = None  # metres, may contain NaN
    name: str = ""
    distance_km: float = float("nan")
    ascent_m: float = float("nan")

    @property
    def date(self) -> pd.Timestamp:
        return pd.Timestamp(self.start).tz_localize(None).normalize() if pd.Timestamp(self.start).tzinfo else pd.Timestamp(self.start).normalize()

    def path_km(self) -> float:
        if len(self.lat) < 2:
            return 0.0
        la, lo = np.radians(self.lat), np.radians(self.lon)
        d = np.sin(np.diff(la) / 2) ** 2 + np.cos(la[:-1]) * np.cos(la[1:]) * np.sin(np.diff(lo) / 2) ** 2
        seg = 6371.0 * 2 * np.arcsin(np.sqrt(d))
        return float(seg[seg < 1.0].sum())  # ignore >1 km jumps (GPS gaps)


@dataclass
class HealthData:
    source: str                                   # "apple" | "garmin"
    daily: pd.DataFrame = field(default_factory=pd.DataFrame)
    nights: pd.DataFrame = field(default_factory=pd.DataFrame)   # index: night date; onset, wake (local), asleep_h, tz
    places: pd.DataFrame = field(default_factory=pd.DataFrame)   # index: date; country (ISO2), tz, how
    tracks: list[Track] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # caveats discovered while loading
    person: str = ""

    # ---------- convenience ----------
    def has(self, col: str, min_days: int = 30) -> bool:
        return col in self.daily and self.daily[col].notna().sum() >= min_days

    @property
    def first_day(self) -> pd.Timestamp | None:
        return self.daily.index.min() if len(self.daily) else None

    @property
    def last_day(self) -> pd.Timestamp | None:
        return self.daily.index.max() if len(self.daily) else None

    def country_by_day(self) -> pd.Series:
        """Country (ISO2) for every day in ``daily``, filling a gap only when
        the days on both sides of it agree. Unknown days are ``None``."""
        if self.places.empty or not len(self.daily):
            return pd.Series(index=self.daily.index, dtype=object)
        idx = pd.date_range(min(self.daily.index.min(), self.places.index.min()),
                            max(self.daily.index.max(), self.places.index.max()))
        c = self.places["country"].reindex(idx)
        f, b = c.ffill(), c.bfill()
        filled = c.where(c.notna(), f.where(f == b))
        return filled.reindex(self.daily.index)

    def with_places(self, home: str | None = None, overrides: list[tuple[str, str, str]] | None = None) -> "HealthData":
        """Copy with locations you supply: ``overrides`` are (start, end, ISO2)
        date ranges that win over recorded places; ``home`` fills every
        remaining day with no location."""
        import copy
        out = copy.copy(self)
        pl = self.places.copy() if not self.places.empty else pd.DataFrame(columns=["country", "tz", "how"])
        for a, b, cc in overrides or []:
            for d in pd.date_range(a, b):
                pl.loc[d, ["country", "tz", "how"]] = [cc.upper(), None, "set by you"]
        pl = pl.sort_index()
        if home and len(self.daily):
            out.places = pl
            known = out.country_by_day()
            missing = known[known.isna()].index
            for d in missing:
                pl.loc[d, ["country", "tz", "how"]] = [home.upper(), None, "home (set by you)"]
            pl = pl.sort_index()
        out.places = pl
        return out

    def summary(self) -> dict:
        d = self.daily
        return {
            "source": self.source,
            "days": int(len(d)),
            "first_day": None if d.empty else str(d.index.min().date()),
            "last_day": None if d.empty else str(d.index.max().date()),
            "columns": {c: int(d[c].notna().sum()) for c in d.columns},
            "nights": int(len(self.nights)),
            "place_days": int(len(self.places)),
            "countries": int(self.places["country"].nunique()) if not self.places.empty else 0,
            "tracks": len(self.tracks),
            "notes": self.notes,
        }
