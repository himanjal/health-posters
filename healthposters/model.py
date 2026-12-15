"""Canonical data model shared by every loader and poster.

Loaders (Apple Health, Garmin) turn an export into a :class:`HealthData`.
Posters only ever read a ``HealthData``, so adding a new data source means
writing one loader, and adding a new poster means writing one module.
"""
from __future__ import annotations

from dataclasses import MISSING, dataclass, field, fields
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
    # Mean heart rate per UTC date (index) and half-hour of the UTC day (columns 0-47),
    # plus ``hr_offset``: the UTC offset (hours) the device recorded on each date.
    hr_profile: pd.DataFrame = field(default_factory=pd.DataFrame)
    hr_offset: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    # UTC offset (hours) the device was in on each date, when the export says so
    # independently of location (Garmin local-vs-GMT timestamps). Used to fill gaps.
    utc_offset: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    notes: list[str] = field(default_factory=list)  # caveats discovered while loading
    person: str = ""

    def __setstate__(self, state):
        """Load data saved by an older version: fill any fields it didn't have."""
        self.__dict__.update(state)
        for f in fields(self):
            if f.name not in self.__dict__:
                self.__dict__[f.name] = f.default_factory() if f.default_factory is not MISSING else f.default

    # ---------- convenience ----------
    def has(self, col: str, min_days: int = 30) -> bool:
        return col in self.daily and self.daily[col].notna().sum() >= min_days

    @property
    def first_day(self) -> pd.Timestamp | None:
        return self.daily.index.min() if len(self.daily) else None

    @property
    def last_day(self) -> pd.Timestamp | None:
        return self.daily.index.max() if len(self.daily) else None

    def country_by_day(self, dates=None, col: str = "country") -> pd.Series:
        """Country (ISO2) for each date (default: every day in ``daily``), filling
        a gap only when the days on both sides agree. Unknown days are ``None``.
        ``col="tz"`` gives the time zone the same way."""
        dates = self.daily.index if dates is None else pd.DatetimeIndex(dates)
        if self.places.empty or not len(dates) or col not in self.places:
            return pd.Series(index=dates, dtype=object)
        idx = pd.date_range(min(dates.min(), self.places.index.min()), max(dates.max(), self.places.index.max()))
        c = self.places[col].reindex(idx)
        f, b = c.ffill(), c.bfill()
        filled = c.where(c.notna(), f.where(f == b))
        return filled.reindex(dates)

    def fill_by_offset(self) -> int:
        """Fill unknown days between two recorded countries using ``utc_offset``:
        a day whose clock matches the country before (and not the one after) is
        put there, and vice versa. Returns how many days were filled."""
        from zoneinfo import ZoneInfo
        from .geo import _tables
        if self.places.empty or self.utc_offset.empty or not len(self.daily):
            return 0
        zones = {}
        for cc, tz, *_ in _tables()[2]:
            zones.setdefault(cc, []).append(tz)

        def offs(cc, day):
            out = set()
            for tz in zones.get(cc, []):
                try:
                    out.add(ZoneInfo(tz).utcoffset((day + pd.Timedelta(hours=12)).to_pydatetime()).total_seconds() / 3600)
                except Exception:
                    pass
            return out
        known = self.country_by_day()
        miss = known.isna()
        run_id = (miss != miss.shift()).cumsum()
        filled = 0
        for _, idx in known[miss].groupby(run_id[miss]).groups.items():
            a, b = idx.min(), idx.max()
            before = known[:a - pd.Timedelta(days=1)].dropna()
            after = known[b + pd.Timedelta(days=1):].dropna()
            if not len(before) or not len(after):
                continue
            pa, pb = before.iat[-1], after.iat[0]
            for d in idx:
                o = self.utc_offset.get(d)
                if o is None or pd.isna(o):
                    continue
                ia = any(abs(o - x) < 0.26 for x in offs(pa, d)); ib = any(abs(o - x) < 0.26 for x in offs(pb, d))
                if ia != ib:
                    self.places.loc[d, ["country", "tz", "how"]] = [pa if ia else pb, None, "clock matched neighbouring country"]
                    filled += 1
        self.places = self.places.sort_index()
        return filled

    def with_places(self, home: str | None = None, overrides: list[tuple[str, str, str]] | None = None,
                    extra: "pd.DataFrame | None" = None) -> "HealthData":
        """Copy with locations you supply: ``overrides`` are (start, end, ISO2)
        date ranges that win over recorded places; ``home`` fills days with no
        location that are probably at home (see below)."""
        import copy
        out = copy.copy(self)
        pl = self.places.copy() if not self.places.empty else pd.DataFrame(columns=["country", "tz", "how"])
        if extra is not None and not extra.empty:
            # another location source (e.g. Google Timeline) fills days the export can't place
            add = extra[~extra.index.isin(pl.index)][["country", "tz", "how"]]
            pl = pd.concat([pl, add]).sort_index()
        for a, b, cc in overrides or []:
            for d in pd.date_range(a, b):
                pl.loc[d, ["country", "tz", "how"]] = [cc.upper(), None, "set by you"]
        pl = pl.sort_index()
        if home and len(self.daily):
            # Fill only gaps that are probably home: before the first or after the
            # last recorded place, long gaps (3+ weeks), or gaps next to a home day.
            # A short gap between two foreign places is most likely travel, so it stays unknown.
            home = home.upper()
            out.places = pl
            known = out.country_by_day()
            first = pl.index.min() if len(pl) else None
            last = pl.index.max() if len(pl) else None
            miss = known.isna()
            run_id = (miss != miss.shift()).cumsum()
            for _, idx in known[miss].groupby(run_id[miss]).groups.items():
                a, b = idx.min(), idx.max()
                before = known[:a - pd.Timedelta(days=1)].dropna()
                after = known[b + pd.Timedelta(days=1):].dropna()
                prev_c = before.iat[-1] if len(before) else None
                next_c = after.iat[0] if len(after) else None
                if (first is None or b < first or a > last or (b - a).days + 1 >= 21
                        or prev_c == home or next_c == home):
                    for d in idx:
                        pl.loc[d, ["country", "tz", "how"]] = [home, None, "home (set by you)"]
            pl = pl.sort_index()
        out.places = pl
        return out

    def place_gaps(self, min_days: int = 3, min_between: int = 7) -> list[dict]:
        """Stretches with no recorded location: unknown days, or days filled with
        the home country. Shown in the app so you can spot trips to add."""
        if not len(self.daily):
            return []
        c = self.country_by_day()
        how = self.places["how"].reindex(self.daily.index) if "how" in self.places else pd.Series(index=self.daily.index, dtype=object)
        # weak = no direct evidence that day: unknown, home-filled, or filled because
        # the same country was recorded on both sides (a short trip can hide there)
        weak = c.isna() | how.isna() | how.astype(str).str.startswith("home")
        run = (weak != weak.shift()).cumsum()
        out = []
        for _, idx in c[weak].groupby(run[weak]).groups.items():
            if len(idx) < min_days:
                continue
            a, b = idx.min(), idx.max()
            prev = c[:a - pd.Timedelta(days=1)]
            prev = prev[~weak.reindex(prev.index, fill_value=False)].dropna()
            nxt = c[b + pd.Timedelta(days=1):]
            nxt = nxt[~weak.reindex(nxt.index, fill_value=False)].dropna()
            steps = self.daily["steps"].reindex(idx).sum() if "steps" in self.daily else float("nan")
            hw = how.reindex(idx).astype(str)
            basis = ("unknown" if c[idx].isna().all() else "home" if hw.str.startswith("home").any() else "between")
            if basis == "between" and len(idx) < min_between:
                continue  # a few untracked nights at the same place are normal
            out.append({"start": str(a.date()), "end": str(b.date()), "days": len(idx), "basis": basis,
                        "filled_as": None if c[idx].isna().all() else c[idx].dropna().iat[0],
                        "before": prev.iat[-1] if len(prev) else None, "after": nxt.iat[0] if len(nxt) else None,
                        "steps": float(steps)})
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
