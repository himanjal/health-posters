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
from .geo import tzinfo_for

# Every daily measure the app knows: column -> (label, unit, format, direction, how a day is totalled).
# direction: +1 higher is generally better, -1 lower is generally better, 0 neither.
# Loaders fill whichever columns their export has; ``sleep_*`` columns are derived from ``nights``.
METRICS = {
    "steps": ("Steps", "", "{:,.0f}", 1, "sum"),
    "distance_km": ("Walking + running distance", "km", "{:.1f}", 1, "sum"),
    "flights": ("Flights climbed", "", "{:.0f}", 1, "sum"),
    "active_kcal": ("Active energy", "kcal", "{:,.0f}", 1, "sum"),
    "exercise_min": ("Exercise minutes", "min", "{:.0f}", 1, "sum"),
    "stand_min": ("Stand minutes", "min", "{:.0f}", 1, "sum"),
    "daylight_min": ("Time in daylight", "min", "{:.0f}", 1, "sum"),
    "rhr": ("Resting heart rate", "bpm", "{:.0f}", -1, "mean"),
    "walking_hr": ("Walking heart rate", "bpm", "{:.0f}", -1, "mean"),
    "hrv": ("Heart rate variability", "ms", "{:.0f}", 1, "mean"),
    "vo2": ("VO2 max", "mL/kg/min", "{:.1f}", 1, "mean"),
    "hr_recovery": ("Heart rate recovery", "bpm", "{:.0f}", 1, "mean"),
    "walk_speed_kmh": ("Walking speed", "km/h", "{:.2f}", 1, "mean"),
    "step_len_cm": ("Step length", "cm", "{:.1f}", 1, "mean"),
    "double_support_pct": ("Double support time", "%", "{:.1f}", -1, "mean"),
    "asymmetry_pct": ("Walking asymmetry", "%", "{:.1f}", -1, "mean"),
    "steadiness_pct": ("Walking steadiness", "%", "{:.0f}", 1, "mean"),
    "stair_up_ms": ("Stair speed up", "m/s", "{:.2f}", 1, "mean"),
    "stair_down_ms": ("Stair speed down", "m/s", "{:.2f}", 1, "mean"),
    "resp_rate": ("Respiratory rate", "breaths/min", "{:.1f}", 0, "mean"),
    "spo2": ("Blood oxygen", "%", "{:.1f}", 1, "mean"),
    "wrist_temp": ("Sleeping wrist temperature", "°C", "{:.2f}", 0, "mean"),
    "audio_db": ("Environmental noise", "dB", "{:.0f}", -1, "mean"),
    "weight_kg": ("Body weight", "kg", "{:.1f}", 0, "mean"),
    "sleep_h": ("Sleep (night before)", "h", "{:.1f}", 0, "night"),
    "bedtime_h": ("Bedtime (night before)", "", "clock", 0, "night"),
    "waketime_h": ("Wake time", "", "clock", 0, "night"),
    "deep_h": ("Deep sleep (night before)", "h", "{:.2f}", 0, "night"),
    "rem_h": ("REM sleep (night before)", "h", "{:.2f}", 0, "night"),
}
DAILY_COLUMNS = {k: v[0] for k, v in METRICS.items() if v[4] != "night"}

# Workout categories, used for colour and grouping. Apple and Garmin type names map onto these.
WORKOUT_KINDS = ["walking", "running", "hiking", "cycling", "swimming", "strength", "cardio", "mind & body", "sports", "outdoor", "other"]

_KIND_WORDS = [
    ("hiking", ("hik", "mountaineer", "snowshoe", "climbing")),
    ("running", ("run", "track")),
    ("walking", ("walk",)),
    ("cycling", ("cycl", "bik", "spinning")),
    ("swimming", ("swim", "water fitness", "diving")),
    ("strength", ("strength", "core training", "weight", "functional")),
    ("cardio", ("hiit", "high intensity", "cardio", "elliptical", "stair", "rowing", "row", "jump", "kickbox", "boxing", "step training", "fitness gaming", "dance")),
    ("mind & body", ("yoga", "pilates", "mind and body", "flexibility", "cooldown", "tai chi", "barre", "breath", "meditation", "stretch")),
    ("outdoor", ("ski", "snowboard", "paddl", "surf", "sail", "skating", "kayak", "fishing", "hunting", "equestrian", "golf", "climb")),
    ("sports", ("ball", "tennis", "soccer", "rugby", "cricket", "hockey", "squash", "badminton", "volley", "lacrosse", "football", "racquet", "pickle", "martial", "fencing", "wrestling", "gymnastics", "bowling", "archery", "curling", "disc")),
]


def workout_kind(name: str) -> str:
    """Map a workout type name (Apple or Garmin, any spelling) to one of WORKOUT_KINDS."""
    low = str(name).lower().replace("_", " ")
    for kind, words in _KIND_WORDS:
        if any(w in low for w in words):
            return kind
    return "other"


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
    t: np.ndarray | None = None    # UTC seconds since 1970 for each point, when the file has times
    hr: np.ndarray | None = None   # heart rate at each point (bpm, NaN where unknown); filled for hikes
    device_climb_m: float = float("nan")   # the watch's own climb for the workout (barometric), when it saved one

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
    # One row per workout: start, end (local), date, type (e.g. "Traditional Strength Training"),
    # kind (one of WORKOUT_KINDS), duration_min, distance_km, kcal, avg_hr, max_hr, tz.
    workouts: pd.DataFrame = field(default_factory=pd.DataFrame)
    # Steps per UTC date (index) and hour of the UTC day (columns 0-23); localised with ``local_bins``.
    steps_hourly: pd.DataFrame = field(default_factory=pd.DataFrame)
    # Sleep-stage segments: night, t0, t1 (local), stage in {"deep","core","rem","awake","asleep","inbed"}.
    sleep_segments: pd.DataFrame = field(default_factory=pd.DataFrame)
    # Apple activity rings per date: move_kcal, move_goal, exercise_min, exercise_goal, stand_h, stand_goal.
    rings: pd.DataFrame = field(default_factory=pd.DataFrame)
    profile: dict = field(default_factory=dict)   # dob (ISO date), sex, as the export states them
    # Minutes asleep per UTC date (index) and hour (columns 0-23), from every sleep record, with or without a time zone.
    sleep_hourly: pd.DataFrame = field(default_factory=pd.DataFrame)
    # Apple Watch stand hours per UTC date: the usual minute past the UTC hour they start on (minute), how many (n), agreement (share).
    stand_minute: pd.DataFrame = field(default_factory=pd.DataFrame)
    # Time-in-daylight records: t0, t1 in UTC minutes since 1970 (see sun.py).
    daylight: pd.DataFrame = field(default_factory=pd.DataFrame)
    # Each day's clock as read from your rhythm (see clock.py): best UTC offset and how clearly.
    clock: pd.DataFrame = field(default_factory=pd.DataFrame)
    clock_report: dict = field(default_factory=dict)       # how each location signal did on your known days
    # Days with no recorded place that can't have been in the country around them: date -> "US,IN".
    # Such days aren't filled from their neighbours (or with home, if home is ruled out).
    not_here: pd.Series = field(default_factory=lambda: pd.Series(dtype=object))
    scope: str = ""                                # human description of an active filter, e.g. "2024 · Italy"

    def __getstate__(self):
        return {k: v for k, v in self.__dict__.items() if not k.startswith("_")}

    def __setstate__(self, state):
        """Load data saved by an older version: fill any fields it didn't have."""
        self.__dict__.update(state)
        for f in fields(self):
            if f.name not in self.__dict__:
                self.__dict__[f.name] = f.default_factory() if f.default_factory is not MISSING else f.default

    # ---------- convenience ----------
    def has(self, col: str, min_days: int = 30) -> bool:
        if METRICS.get(col, ("",) * 5)[4] == "night":
            return col in self.daily_plus() and self.daily_plus()[col].notna().sum() >= min_days
        return col in self.daily and self.daily[col].notna().sum() >= min_days

    def daily_plus(self) -> pd.DataFrame:
        """``daily`` plus sleep of the night before each day (sleep_h, bedtime_h,
        waketime_h, deep_h, rem_h), so every measure lines up on the same date."""
        cache = self.__dict__.get("_daily_plus")
        if cache is not None and cache[0] is self.daily and cache[1] is self.nights:
            return cache[2]
        D = self.daily.copy()
        if not self.nights.empty and "asleep_h" in self.nights:
            N = self.nights
            nxt = N.index + pd.Timedelta(days=1)   # a night belongs to the day you wake up
            cols = {"sleep_h": "asleep_h", "bedtime_h": "onset_h", "waketime_h": "wake_h", "deep_h": "deep_h", "rem_h": "rem_h"}
            for out, src in cols.items():
                if src in N:
                    s = pd.Series(N[src].to_numpy(dtype=float), index=nxt)
                    if out == "waketime_h":
                        s = s - 24
                    s = s[~s.index.duplicated()]
                    D = D.reindex(D.index.union(s.index)) if len(D) else pd.DataFrame(index=s.index)
                    D[out] = s.reindex(D.index)
        self.__dict__["_daily_plus"] = (self.daily, self.nights, D)
        return D

    def available_metrics(self, min_days: int = 30) -> list[str]:
        D = self.daily_plus()
        return [k for k in METRICS if k in D and D[k].notna().sum() >= min_days]

    def local_bins(self, prof: pd.DataFrame, per_day: int) -> pd.DataFrame:
        """Shift a per-UTC-day profile (columns 0..per_day-1) to local time, using the
        time zone of each day's place where known, else the offset the device recorded."""
        if prof.empty:
            return prof
        tz = self.country_by_day(prof.index, col="tz") if "tz" in self.places else pd.Series(index=prof.index, dtype=object)
        rows = {}
        from zoneinfo import ZoneInfo
        for d, row in prof.iterrows():
            off = None
            z = tz.get(d)
            if isinstance(z, str):
                try:
                    off = tzinfo_for(z).utcoffset((d + pd.Timedelta(hours=12)).to_pydatetime()).total_seconds() / 3600
                except Exception:
                    off = None
            if off is None:
                off = float(self.hr_offset.get(d, 0.0)) if len(self.hr_offset) else 0.0
            rows[d] = np.roll(row.reindex(range(per_day)).to_numpy(dtype=float), int(round(off * per_day / 24)))
        return pd.DataFrame.from_dict(rows, orient="index", columns=range(per_day))

    def filter(self, start=None, end=None, countries=None, days: str = "all") -> "HealthData":
        """Copy restricted to a date range, a set of countries (ISO2; "??" for days with
        no location) and/or weekdays or weekends. Places are resolved first (gaps filled),
        so a filtered copy keeps the same country for every day it keeps."""
        import copy
        out = copy.copy(self)
        for k in [k for k in out.__dict__ if k.startswith("_")]:
            out.__dict__.pop(k)          # derived caches belong to the unfiltered data
        out.__dict__["_full"] = self.__dict__.get("_full") or self   # baselines (fitness score) use all your history
        dates = self.daily.index
        if not self.nights.empty:
            dates = dates.union(self.nights.index)
        if not self.workouts.empty:
            dates = dates.union(pd.DatetimeIndex(self.workouts["date"].unique()))
        if not len(dates):
            return out
        cmap = self.country_by_day(dates)
        tmap = self.country_by_day(dates, col="tz") if "tz" in self.places else pd.Series(index=dates, dtype=object)
        keep = pd.Series(True, index=dates)
        start = pd.Timestamp(start) if start else None
        end = pd.Timestamp(end) if end else None
        if start is not None:
            keep &= dates >= start
        if end is not None:
            keep &= dates <= end
        if days == "weekdays":
            keep &= dates.weekday < 5
        elif days == "weekends":
            keep &= dates.weekday >= 5
        if countries:
            want = {c.upper() for c in countries}
            keep &= cmap.fillna("??").isin(want).to_numpy()
        ok = set(keep[keep].index)
        sel = lambda idx: pd.Index(idx).isin(ok)
        out.daily = self.daily[sel(self.daily.index)]
        if not self.nights.empty:
            out.nights = self.nights[sel(self.nights.index)]
        if not self.sleep_segments.empty:
            out.sleep_segments = self.sleep_segments[sel(self.sleep_segments["night"])]
        if not self.workouts.empty:
            out.workouts = self.workouts[sel(self.workouts["date"])]
        for name in ("hr_profile", "steps_hourly", "rings"):
            df = getattr(self, name)
            if not df.empty:
                setattr(out, name, df[sel(df.index)])
        out.tracks = [t for t in self.tracks if t.date in ok]
        kept = sorted(ok)
        how = self.places["how"].reindex(kept) if "how" in self.places else pd.Series(index=kept, dtype=object)
        pl = pd.DataFrame({"country": cmap.reindex(kept), "tz": tmap.reindex(kept), "how": how.fillna("between two days in the same place")},
                          index=pd.DatetimeIndex(kept))
        out.places = pl[pl["country"].notna()]
        return out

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
        if len(self.not_here):
            # a filled-in country that the day's own evidence rules out stays unknown
            cc = self.places["country"].reindex(idx)
            cf = cc.where(cc.notna(), cc.ffill().where(cc.ffill() == cc.bfill()))
            nh = self.not_here.reindex(idx)
            bad = cc.isna() & nh.notna() & np.array([isinstance(n, str) and isinstance(v, str) and v in n.split(",")
                                                     for n, v in zip(nh, cf)], dtype=bool)
            filled = filled.where(~bad)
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
                    out.add(tzinfo_for(tz).utcoffset((day + pd.Timedelta(hours=12)).to_pydatetime()).total_seconds() / 3600)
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
                        if home in str(self.not_here.get(d, "")).split(","):
                            continue        # the day's own evidence says it wasn't home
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
        runs = []
        for _, idx in c[weak].groupby(run[weak]).groups.items():
            runs += self._split_by_stand(pd.DatetimeIndex(idx))
        for idx in runs:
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
            h = None
            if not self.clock.empty:
                from .clock import hint
                h = hint(self, a, b, prev.iat[-1] if len(prev) else None, nxt.iat[0] if len(nxt) else None)
            if basis == "between" and len(idx) < min_between and not (h and h["away"]):
                continue  # a few untracked nights at the same place are normal
            if basis == "between" and h and h.get("confirms") and not h["away"]:
                continue  # the day's own clues point at the country it's counted as
            out.append({"start": str(a.date()), "end": str(b.date()), "days": len(idx), "basis": basis,
                        "filled_as": None if c[idx].isna().all() else c[idx].dropna().iat[0],
                        "before": prev.iat[-1] if len(prev) else None, "after": nxt.iat[0] if len(nxt) else None,
                        "steps": float(steps), "clock": h})
        return out

    def _split_by_stand(self, idx: pd.DatetimeIndex, min_len: int = 2) -> list[pd.DatetimeIndex]:
        """Split a stretch where the clues change: the watch's stand hours start at a different
        minute past the UTC hour (:00 at home, :30 in India), or the countries ruled out change.
        Each part was lived on a different clock."""
        if len(idx) < 2 * min_len:
            return [idx]
        st = self.stand_minute
        m = (st[(st["n"] >= 6) & (st["share"] >= 0.8)]["minute"].reindex(idx).ffill().bfill()
             if not st.empty else pd.Series(np.nan, index=idx))
        nh = self.not_here.reindex(idx).fillna("") if len(self.not_here) else pd.Series("", index=idx)
        key = m.astype(str) + "|" + nh.astype(str)
        if key.nunique() < 2:
            return [idx]
        seg = (key != key.shift()).cumsum()
        parts = [pd.DatetimeIndex(g) for _, g in key.groupby(seg).groups.items()]
        merged = []
        for p in parts:                  # a day or two of different clues is travel, not a stay
            if merged and len(p) < min_len:
                merged[-1] = merged[-1].append(p)
            else:
                merged.append(p)
        return merged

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
            "workouts": int(len(self.workouts)),
            "metrics": self.available_metrics(14),
            "notes": self.notes,
        }
