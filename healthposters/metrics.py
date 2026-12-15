"""Derived measures shared by posters and the Explore dashboard.

* :func:`fitness_score` – one 0–100 number per day from every fitness signal the
  export has, each scored against your own history.
* :func:`records` – personal bests and streaks.
* :func:`relations` / :func:`pair` – which measures move together, day to day.

Everything here describes your own data. None of it is a medical assessment, and
none of the comparisons claims a cause.
"""
from __future__ import annotations

from .dates import when as fmt_when
import math

import numpy as np
import pandas as pd

from .model import METRICS, HealthData

# key, label, direction, default weight, how to smooth
FITNESS = [
    ("vo2", "Cardio fitness (VO2 max)", 1, 25, "sparse"),
    ("rhr", "Resting heart rate", -1, 20, "median"),
    ("hrv", "Heart rate variability", 1, 15, "median"),
    ("steps", "Daily movement (steps)", 1, 15, "mean"),
    ("exercise_min", "Exercise minutes", 1, 10, "mean"),
    ("walk_speed_kmh", "Walking speed", 1, 5, "median"),
    ("sleep_h", "Sleep (closeness to 7.5 h)", 1, 10, "sleep"),
]
FITNESS_COLORS = {"vo2": "#D2572B", "rhr": "#B0476B", "hrv": "#8A5A97", "steps": "#2F6B5A",
                  "exercise_min": "#D9A12B", "walk_speed_kmh": "#3B73A8", "sleep_h": "#5B7A99"}
SLEEP_TARGET = 7.5


def full(data: HealthData) -> HealthData:
    """The unfiltered data a filtered copy came from (scores use your whole history as the baseline)."""
    return data.__dict__.get("_full") or data


def fitness_components(data: HealthData) -> list[tuple]:
    D = full(data).daily_plus()
    return [c for c in FITNESS if c[0] in D and D[c[0]].notna().sum() >= (3 if c[4] == "sparse" else 30)]


def fitness_score(data: HealthData, weights: dict | None = None, window: int = 28) -> pd.DataFrame:
    """Daily fitness score, 0–100, with one column per component and ``score``.

    Each component is smoothed over the trailing ``window`` days, then turned into a
    percentile of your own history (50 = a typical stretch for you, 100 = your best).
    The score is the weighted mean of the components available that day; days
    covering less than 40% of the total weight are left blank."""
    src = full(data)
    D = src.daily_plus()
    comps = fitness_components(data)
    if not comps or D.empty:
        return pd.DataFrame()
    idx = pd.date_range(D.index.min(), D.index.max())
    D = D.reindex(idx)
    mp = max(3, window // 4)
    out = pd.DataFrame(index=idx)
    for key, _, direction, _, how in comps:
        s = D[key].astype(float)
        if how == "sparse":   # VO2 max is estimated every few days or weeks
            s = s.ffill(limit=60).rolling(window, min_periods=1).median()
        elif how == "sleep":
            s = -(s - SLEEP_TARGET).abs()
            s = s.rolling(window, min_periods=mp).mean()
        elif how == "mean":
            s = s.rolling(window, min_periods=mp).mean()
        else:
            s = s.rolling(window, min_periods=mp).median()
        out[f"raw_{key}"] = s if how != "sleep" else D[key].rolling(window, min_periods=mp).mean()
        out[key] = (s * direction).rank(pct=True) * 100
    w = {k: float((weights or {}).get(k, dw)) for k, _, _, dw, _ in comps}
    keys = [k for k, *_ in comps]
    W = pd.DataFrame({k: np.where(out[k].notna(), w[k], 0.0) for k in keys}, index=idx)
    tot = sum(w.values())
    num = sum(out[k].fillna(0) * W[k] for k in keys)
    cover = W.sum(axis=1)
    out["score"] = (num / cover.replace(0, np.nan)).where(cover >= 0.4 * tot if tot else False)
    out["coverage"] = cover / tot if tot else 0
    if data is not src and len(data.daily):
        out = out.loc[data.daily.index.min():data.daily.index.max()]
        out = out[out.index.isin(data.daily.index)]   # country / weekday filters keep only their days
        out = out.reindex(pd.date_range(out.index.min(), out.index.max())) if len(out) else out
    return out


# ---------------------------------------------------------------- records
def _runs(mask: pd.Series):
    """Longest run of True in a daily boolean series: (length, start, end)."""
    if mask.empty:
        return 0, None, None
    m = mask.reindex(pd.date_range(mask.index.min(), mask.index.max()), fill_value=False).astype(bool)
    grp = (m != m.shift()).cumsum()
    best = (0, None, None)
    for _, g in m[m].groupby(grp[m]):
        if len(g) > best[0]:
            best = (len(g), g.index[0], g.index[-1])
    return best


def records(data: HealthData, opts) -> list[dict]:
    """Personal bests and streaks: dicts with group, label, value, when, note, day."""
    D = data.daily_plus()
    out = []

    def add(group, label, value, when=None, note="", day=None):
        out.append({"group": group, "label": label, "value": value, "when": when or "", "note": note,
                    "day": str(day.date()) if isinstance(day, pd.Timestamp) else None})

    fmt_d = lambda d: f"{fmt_when(d, '%-d %b %Y')}"
    span = lambda a, b: f"{fmt_when(a, '%-d %b %Y')} – {fmt_when(b, '%-d %b %Y')}"
    if "steps" in D and D.steps.notna().sum() >= 7:
        s = D.steps.dropna()
        add("Movement", "Biggest day", f"{s.max():,.0f} steps", fmt_d(s.idxmax()), day=s.idxmax())
        n, a, b = _runs(s >= 10000)
        if n >= 2:
            add("Movement", "Longest 10,000-step streak", f"{n} days", span(a, b), day=b)
        wk = s.reindex(pd.date_range(s.index.min(), s.index.max())).rolling(7, min_periods=7).sum().dropna()
        if len(wk):
            e = wk.idxmax()
            add("Movement", "Biggest week", f"{wk.max():,.0f} steps", span(e - pd.Timedelta(days=6), e), day=e)
        mo = s.resample("MS").mean()
        mo = mo[s.resample("MS").size() >= 20]
        if len(mo):
            add("Movement", "Most active month", f"{mo.max():,.0f} steps/day", f"{mo.idxmax():%B %Y}")
    if "distance_km" in D and D.distance_km.notna().sum() >= 7:
        s = D.distance_km.dropna()
        add("Movement", "Farthest day on foot", f"{opts.dist(s.max()):.1f} {opts.dist_unit}", fmt_d(s.idxmax()), day=s.idxmax())
    if "flights" in D and D.flights.notna().sum() >= 7:
        s = D.flights.dropna()
        add("Movement", "Most flights climbed", f"{s.max():.0f} flights", fmt_d(s.idxmax()), day=s.idxmax())
    if "rhr" in D and D.rhr.notna().sum() >= 30:
        m = D.rhr.rolling("30D", min_periods=15).median().dropna()
        if len(m):
            add("Heart", "Calmest resting heart", f"{m.min():.0f} bpm", f"30 days to {fmt_d(m.idxmin())}", "30-day median", day=m.idxmin())
    if "hrv" in D and D.hrv.notna().sum() >= 30:
        m = D.hrv.rolling("30D", min_periods=10).median().dropna()
        if len(m):
            add("Heart", "Highest heart rate variability", f"{m.max():.0f} ms", f"30 days to {fmt_d(m.idxmax())}", "30-day median", day=m.idxmax())
    if "vo2" in D and D.vo2.notna().sum() >= 3:
        s = D.vo2.dropna()
        add("Heart", "Peak VO2 max", f"{s.max():.1f}", fmt_d(s.idxmax()), "mL/kg/min, the watch’s estimate", day=s.idxmax())
    if not data.nights.empty and len(data.nights) >= 14:
        N = data.nights
        add("Sleep", "Longest night", f"{N.asleep_h.max():.1f} h", fmt_d(N.asleep_h.idxmax()), day=N.asleep_h.idxmax() + pd.Timedelta(days=1))
        n, a, b = _runs(N.asleep_h >= 7)
        if n >= 2:
            add("Sleep", "Longest run of 7-hour nights", f"{n} nights", span(a, b))
        mid = ((N.onset_h + N.wake_h) / 2)
        sd = mid.resample("MS").std()[mid.resample("MS").size() >= 14].dropna()
        if len(sd):
            add("Sleep", "Most regular month", f"±{sd.min() * 60:.0f} min", f"{sd.idxmin():%B %Y}", "spread of the middle of the night")
    W = data.workouts
    if not W.empty:
        w = W.dropna(subset=["duration_min"])
        if len(w):
            r = w.loc[w.duration_min.idxmax()]
            add("Workouts", "Longest workout", _dur(r.duration_min), f"{r.type} · {fmt_d(r.date)}", day=r.date)
        wd = W.dropna(subset=["distance_km"])
        if len(wd):
            r = wd.loc[wd.distance_km.idxmax()]
            add("Workouts", "Farthest workout", f"{opts.dist(r.distance_km):.1f} {opts.dist_unit}", f"{r.type} · {fmt_d(r.date)}", day=r.date)
        per_wk = W.set_index("start").resample("W-SUN").size()
        if len(per_wk):
            add("Workouts", "Busiest week", f"{per_wk.max()} workouts", f"week to {fmt_d(per_wk.idxmax())}")
        add("Workouts", "All workouts", f"{len(W):,}", f"{W.duration_min.sum() / 60:,.0f} hours", f"{W.kind.nunique()} kinds")
    tops = [(float(np.nanmax(t.ele)), t) for t in data.tracks if t.ele is not None and np.isfinite(t.ele).any()]
    if tops:
        hv, ht = max(tops, key=lambda x: x[0])
        add("Places", "Highest point", f"{opts.height(hv):,.0f} {opts.height_unit}", fmt_d(ht.date), "GPS altitude", day=ht.date)
        climb = pd.Series({t.date: t.ascent_m for t in data.tracks if np.isfinite(t.ascent_m)}).groupby(level=0).sum()
        if len(climb) and climb.max() > 0:
            add("Places", "Biggest climb in a day", f"{opts.height(climb.max()):,.0f} {opts.height_unit}", fmt_d(climb.idxmax()), day=climb.idxmax())
    c = data.country_by_day().dropna()
    if c.nunique() >= 2:
        per_m = c.groupby(c.index.to_period("M")).nunique()
        add("Places", "Most countries in a month", f"{per_m.max()}", f"{per_m.idxmax().to_timestamp():%B %Y}")
        add("Places", "Countries recorded", f"{c.nunique()}", f"{len(c):,} days placed")
    return out


def _dur(minutes: float) -> str:
    h, m = divmod(int(round(minutes)), 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


# ---------------------------------------------------------------- relations
SAME_THING = [{"steps", "distance_km"}, {"sleep_h", "deep_h"}, {"sleep_h", "rem_h"}, {"deep_h", "rem_h"},
              {"active_kcal", "exercise_min"}, {"active_kcal", "steps"}, {"active_kcal", "distance_km"},
              {"bedtime_h", "waketime_h"}, {"rhr", "walking_hr"}, {"sleep_h", "waketime_h"}, {"sleep_h", "bedtime_h"}]


def same_thing(x: str, y: str) -> bool:
    """Pairs that are mechanically linked (one measure contains the other, or both
    describe the same night), so a link between them says little."""
    night = lambda k: METRICS.get(k, ("",) * 5)[4] == "night"
    return {x, y} in SAME_THING or (night(x) and night(y))


def _frame(data: HealthData, mode: str) -> pd.DataFrame:
    D = data.daily_plus()
    D = D.reindex(pd.date_range(D.index.min(), D.index.max())) if len(D) else D
    if mode == "norm":
        # compare each day with your own recent normal (median of the 28 days before)
        D = D - D.rolling(28, min_periods=7).median().shift(1)
    return D


def relations(data: HealthData, mode: str = "norm", lag: int = 0, min_n: int = 30, metrics: list[str] | None = None) -> pd.DataFrame:
    """Spearman correlation of X on a day with Y ``lag`` days later, for every pair
    of measures with enough days. Columns: x, y, r, n."""
    D = _frame(data, mode)
    keys = metrics or [k for k in data.available_metrics(min_n) if k in D]
    keys = [k for k in keys if k in D]
    rows = []
    vals = {k: D[k].to_numpy(dtype=float) for k in keys}
    for x in keys:
        a = vals[x]
        for y in keys:
            if x == y and lag == 0:
                continue
            b = np.roll(vals[y], -lag) if lag else vals[y]
            if lag:
                b = b.copy(); b[len(b) - lag:] = np.nan
            ok = ~np.isnan(a) & ~np.isnan(b)
            n = int(ok.sum())
            if n < min_n:
                continue
            ra, rb = pd.Series(a[ok]).rank().to_numpy(), pd.Series(b[ok]).rank().to_numpy()
            if ra.std() == 0 or rb.std() == 0 or len(np.unique(a[ok])) < 3 or len(np.unique(b[ok])) < 3:
                continue
            r = float(np.corrcoef(ra, rb)[0, 1])
            if np.isfinite(r):
                rows.append({"x": x, "y": y, "r": r, "n": n, "same": same_thing(x, y)})
    return pd.DataFrame(rows, columns=["x", "y", "r", "n", "same"])


def pair(data: HealthData, x: str, y: str, lag: int = 0, mode: str = "raw", bins: int = 8):
    """Aligned (x, y) values and binned medians of y across quantiles of x."""
    D = _frame(data, mode)
    a, b = D[x], D[y].shift(-lag)
    ok = a.notna() & b.notna()
    P = pd.DataFrame({"x": a[ok], "y": b[ok]})
    if len(P) < 10:
        return P, pd.DataFrame()
    q = pd.qcut(P.x.rank(method="first"), min(bins, max(2, len(P) // 15)), labels=False)
    B = P.groupby(q).agg(x=("x", "median"), y=("y", "median"), lo=("y", lambda v: v.quantile(0.25)),
                         hi=("y", lambda v: v.quantile(0.75)), n=("y", "size"))
    return P, B


def spearman(a: pd.Series, b: pd.Series) -> float:
    """Rank correlation (no SciPy needed)."""
    return float(np.corrcoef(a.rank().to_numpy(), b.rank().to_numpy())[0, 1])


def strength(r: float) -> str:
    a = abs(r)
    return "barely" if a < 0.1 else "weakly" if a < 0.25 else "moderately" if a < 0.45 else "strongly"


def label(key: str) -> str:
    return METRICS.get(key, (key,))[0]


def fmt(key: str, v: float, opts=None) -> str:
    """Format a value of a measure for display, honouring units."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    lab, unit, f, *_ = METRICS.get(key, (key, "", "{:.1f}", 0, ""))
    if f == "clock":
        return clock(v)
    if opts is not None and key in ("distance_km",):
        return f"{opts.dist(v):.1f} {opts.dist_unit}"
    if opts is not None and key == "walk_speed_kmh":
        return f"{opts.dist(v):.2f} {'mph' if opts.units == 'imperial' else 'km/h'}"
    if opts is not None and key == "weight_kg" and opts.units == "imperial":
        return f"{v / 0.45359237:.1f} lb"
    return f.format(v) + (f" {unit}" if unit else "")


def clock(h: float) -> str:
    h = h % 24
    hh, mm = int(h), int(round((h % 1) * 60))
    if mm == 60:
        hh, mm = hh + 1, 0
    return f"{hh % 12 or 12}:{mm:02d}{'am' if hh % 24 < 12 else 'pm'}"
