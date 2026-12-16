"""Where were you? Read it from when your day happens.

Apple writes every timestamp in the export in the time zone of the phone that
made the export, so a record's clock time says nothing about where it was made.
Its moment in UTC is right, though, and people keep their local rhythm: steps
stop at night, sleep starts in the evening. So each day's rhythm in UTC shows
roughly which UTC offset the person was living by.

That alone can't name a country (many share an offset) and is too blurry to
place a day on its own, so it is used only to choose between the countries
recorded just before and just after a stretch of unknown days, when their clocks
differ by two hours or more. Before it is trusted, it is tested on the days
whose place is already known: it is used only if it picks the right clock on
at least ``TARGET`` of them, at a confidence threshold chosen by that test.

Apple Watch stand hours add an exact signal: they start on the hour of the
*local* clock, so in India (UTC+5:30) they start at half past the UTC hour, in
Nepal (UTC+5:45) at a quarter past.

Daylight logged by the watch is a physical check (see sun.py): it rules out any
country where the sun was down at that moment.

Each signal is tested on your days with a known place first, and used only if
it holds there.
"""
from __future__ import annotations

from functools import lru_cache
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from .geo import tzinfo_for

ACTIVE_STEPS = 30        # steps in an hour that count as up and about
MIN_HOURS = 20           # hours of the local day the data must cover
MIN_ACTIVE = 3           # active hours a day needs to show a rhythm
MIN_GAP_H = 2.0          # clocks closer than this can't be told apart
TARGET = 0.98            # share of known days the clock must get right
MIN_TEST_DAYS = 60
OFFSETS = np.arange(-12, 15)   # whole-hour offsets tried when reading a day freely


@lru_cache(maxsize=None)
def tz_offset(tz: str, day: pd.Timestamp) -> float | None:
    try:
        return tzinfo_for(tz).utcoffset((pd.Timestamp(day) + pd.Timedelta(hours=12)).to_pydatetime()).total_seconds() / 3600
    except Exception:
        return None


@lru_cache(maxsize=None)
def _country_zones(cc: str) -> tuple[str, ...]:
    from .geo import _tables
    return tuple(tz for c, tz, *_ in _tables()[2] if c == cc)


def country_offsets(cc: str, day: pd.Timestamp) -> set[float]:
    return {o for o in (tz_offset(z, day) for z in _country_zones(cc)) if o is not None}


def stand_minute_for(off: float) -> int:
    """Minute past the UTC hour that a local hour starts on, at this UTC offset."""
    return int(round((-off * 60) % 60)) % 60


def fmt_offset(off: float) -> str:
    sign = "+" if off >= 0 else "−"
    h, m = divmod(round(abs(off) * 60), 60)
    return f"UTC{sign}{h}" + (f":{m:02d}" if m else "")


class Clock:
    """Hour-by-hour steps in UTC, read against a person's usual day."""

    def __init__(self, data):
        sh = data.steps_hourly
        self.ok = not sh.empty
        st = data.stand_minute
        self.stand = st[(st["n"] >= 6) & (st["share"] >= 0.8)]["minute"] if not st.empty else pd.Series(dtype=float)
        self.q = None
        if not self.ok:
            return
        lo, hi = sh.index.min() - pd.Timedelta(days=2), sh.index.max() + pd.Timedelta(days=2)
        self.base = lo
        n = (hi - lo).days + 1
        self.act = np.zeros(n * 24, dtype=bool)
        self.pres = np.zeros(n * 24, dtype=bool)
        rows = ((sh.index - lo).days.to_numpy()[:, None] * 24 + np.arange(24)).ravel()
        vals = sh.reindex(columns=range(24)).to_numpy(dtype=float).ravel()
        self.pres[rows] = True                       # a day with any step records covers all its hours
        self.act[rows] = np.nan_to_num(vals) >= ACTIVE_STEPS

    def _take(self, days: pd.DatetimeIndex, offs: np.ndarray):
        t0 = (days - self.base).days.to_numpy() * 24 - np.round(offs).astype(int)
        ix = t0[:, None] + np.arange(24)
        ok = (ix >= 0) & (ix < len(self.act))
        ix = np.clip(ix, 0, len(self.act) - 1)
        pres = self.pres[ix] & ok
        return self.act[ix] & pres, pres

    def usable(self, days, offs) -> np.ndarray:
        a, p = self._take(days, np.broadcast_to(np.asarray(offs, dtype=float), (len(days),)))
        return (p.sum(1) >= MIN_HOURS) & (a.sum(1) >= MIN_ACTIVE)

    def fit(self, days: pd.DatetimeIndex, offs: np.ndarray):
        """Learn the usual local day (weekdays and weekends apart) from days whose clock is known."""
        a, p = self._take(days, offs)
        we = np.asarray(days.weekday >= 5)
        q = {}
        for k, m in (("wd", ~we), ("we", we)):
            if m.sum() < 10:
                m = np.ones_like(we)
            q[k] = np.clip((a[m].sum(0) + 1) / (p[m].sum(0) + 2), 0.03, 0.97)
        self.q = q

    def ll(self, days: pd.DatetimeIndex, offs) -> np.ndarray:
        """How well each day fits the usual rhythm if lived at the given UTC offset (log-likelihood)."""
        offs = np.broadcast_to(np.asarray(offs, dtype=float), (len(days),))
        a, p = self._take(days, offs)
        we = np.asarray(days.weekday >= 5)[:, None]
        q = np.where(we, self.q["we"], self.q["wd"])
        return (np.where(a, np.log(q), np.log1p(-q)) * p).sum(1)

    def free(self, days: pd.DatetimeIndex):
        """Best whole-hour offset for each day, and its lead over the best one more than 2 h away."""
        L = np.stack([self.ll(days, np.full(len(days), o)) for o in OFFSETS], axis=1)
        best = L.argmax(1)
        far = np.abs(OFFSETS[None, :] - OFFSETS[best][:, None]) > 2
        lead = L.max(1) - np.where(far, L, -np.inf).max(1)
        return OFFSETS[best].astype(float), lead, L.max(1)

    def stand_on(self, days) -> np.ndarray:
        return self.stand.reindex(days).to_numpy(dtype=float)


class Sun:
    """Time-in-daylight records, grouped by UTC date, tested against where the sun was up."""

    def __init__(self, data):
        D = data.daylight
        self.ok = D is not None and not D.empty
        if self.ok:
            mid = (D["t0"] + D["t1"]) // 2
            self.day = pd.to_datetime(mid, unit="m").dt.normalize().to_numpy()
            self.t0, self.t1 = D["t0"].to_numpy(dtype=float), D["t1"].to_numpy(dtype=float)
        self._cache = {}

    def _sel(self, d):
        return np.flatnonzero(self.day == np.datetime64(pd.Timestamp(d)))

    def count(self, days) -> np.ndarray:
        if not self.ok:
            return np.zeros(len(days), dtype=int)
        c = pd.Series(self.day).value_counts()
        return c.reindex(pd.DatetimeIndex(days)).fillna(0).astype(int).to_numpy()

    def impossible(self, days, cc: str) -> np.ndarray:
        """Daylight records on each day that couldn't have been in ``cc`` (sun down everywhere there)."""
        from .sun import possible
        out = np.zeros(len(days), dtype=int)
        if not self.ok:
            return out
        for i, d in enumerate(pd.DatetimeIndex(days)):
            key = (d, cc)
            if key not in self._cache:
                ix = self._sel(d)
                self._cache[key] = int((~possible(self.t0[ix], self.t1[ix], cc)).sum()) if len(ix) else 0
            out[i] = self._cache[key]
        return out

    def records(self, start, end, per_day: int = 8, max_days: int = 20):
        """Daylight records between two dates: per day, up to ``per_day`` spread over the time of
        day (the earliest and latest kept), for up to ``max_days`` days. Returns t0, t1, day."""
        if not self.ok:
            return np.array([]), np.array([]), np.array([])
        a, b = np.datetime64(pd.Timestamp(start)), np.datetime64(pd.Timestamp(end))
        ix = np.flatnonzero((self.day >= a) & (self.day <= b))
        days = np.unique(self.day[ix])
        if len(days) > max_days:
            days = days[np.linspace(0, len(days) - 1, max_days).astype(int)]
        keep = []
        for d in days:
            j = ix[self.day[ix] == d]
            j = j[np.argsort(self.t0[j])]
            keep.append(j[np.unique(np.linspace(0, len(j) - 1, min(per_day, len(j))).astype(int))])
        ix = np.concatenate(keep) if keep else ix[:0]
        return self.t0[ix], self.t1[ix], self.day[ix]


def _known(data) -> pd.DataFrame:
    """Days with a recorded time zone (not filled in), with their UTC offset; travel days left out."""
    pl = data.places
    if pl.empty or "tz" not in pl:
        return pd.DataFrame(columns=["tz", "country", "off"])
    k = pl[pl["tz"].notna() & pl["country"].notna()][["tz", "country"]].copy()
    k["off"] = [tz_offset(z, d) for z, d in zip(k["tz"], k.index)]
    k = k[k["off"].notna()]
    prev, nxt = k["off"].shift(1), k["off"].shift(-1)
    steady = (prev.isna() | (prev == k["off"])) & (nxt.isna() | (nxt == k["off"]))
    return k[steady]


def stand_fits(minute: float, offsets, proven: bool) -> bool | None:
    """Do stand hours starting ``minute`` past the UTC hour fit any of these UTC offsets?
    A minute that isn't 0 can only come from a local clock off the whole hour, so it is
    always meaningful; 0 means something only once proven on your own days. None = no evidence."""
    if minute is None or np.isnan(minute) or (minute == 0 and not proven):
        return None
    return any(stand_minute_for(o) == int(minute) for o in offsets)


def validate(clock: Clock, sun: Sun, known: pd.DataFrame) -> dict:
    """Test every signal on days whose place is known, before using it on days that aren't.

    Rhythm: learn the usual day from half of the known days; on the other half compare the
    true offset with every other offset you've lived in (2+ hours away) and pick the smallest
    lead that is right ``TARGET`` of the time. Also check how close a free reading gets.
    Stand hours: do they start on the local hour? Daylight: is it ever logged where the sun was down?"""
    rep = {"days": 0, "threshold": None, "precision": None, "coverage": None, "free_lead": None,
           "stand": None, "sun": None}
    if len(known) < MIN_TEST_DAYS:
        return rep
    rep["days"] = int(len(known))
    # ----- rhythm -----
    if clock.ok:
        days = pd.DatetimeIndex(known.index)
        offs = known["off"].to_numpy(dtype=float)
        use = clock.usable(days, offs)
        days, offs = days[use], offs[use]
        rep["rhythm_days"] = int(len(days))
        if len(days) >= MIN_TEST_DAYS:
            lived = np.unique(np.round(offs * 4) / 4)
            fold = (days.isocalendar().week.to_numpy() % 2).astype(bool)
            margins, reads, aways = [], [], []
            for f in (False, True):
                tr, te = fold != f, fold == f
                if tr.sum() < 30 or te.sum() == 0:
                    continue
                clock.fit(days[tr], offs[tr])
                lt = clock.ll(days[te], offs[te])
                m0 = offs[te].mean()
                for r in list(lived) + [m0 + 3, m0 - 3, m0 + 6, m0 - 6]:
                    far = np.abs(offs[te] - r) >= MIN_GAP_H
                    if far.any():
                        margins.append(lt[far] - clock.ll(days[te][far], np.full(far.sum(), r)))
                fb, lead, _ = clock.free(days[te])
                d = np.abs(((fb - offs[te]) + 12) % 24 - 12)
                reads.append(np.stack([lead, d <= 1.5], axis=1))
                aways.append(away_margin(clock, days[te], list(known.loc[days[te], "country"])))
            clock.fit(days, offs)
            if margins:
                m = np.concatenate(margins)
                for th in (2, 3, 4, 5, 6, 8, 10, 12, 15, 20):
                    right, wrong = (m > th).sum(), (m < -th).sum()
                    # right often enough, and sure often enough to be worth using (a handful of lucky calls proves nothing)
                    if right >= 50 and (right + wrong) >= 0.1 * len(m) and right / (right + wrong) >= TARGET:
                        rep.update(threshold=float(th), precision=float(right / (right + wrong)), coverage=float((right + wrong) / len(m)))
                        break
            if aways:
                # "not this country at all": how often does a known day look clearly lived on another clock?
                A = np.concatenate(aways)
                A = A[np.isfinite(A)]
                for th in (4, 6, 8, 10, 12, 15, 20, 25, 30):
                    if len(A) >= 100 and (A > th).mean() <= 0.005:
                        rep.update(away_th=float(th), away_false=float((A > th).mean()))
                        break
            if reads:
                R = np.concatenate(reads)
                for L in (2, 4, 6, 8, 10, 15, 20, 30):
                    sel = R[:, 0] > L
                    if sel.sum() >= 30 and sel.mean() >= 0.2 and R[sel, 1].mean() >= 0.9:
                        rep.update(free_lead=float(L), free_acc=float(R[sel, 1].mean()))
                        break
    # ----- stand hours -----
    st = clock.stand_on(pd.DatetimeIndex(known.index))
    have = ~np.isnan(st)
    if have.any():
        exp = np.array([stand_minute_for(o) for o in known["off"]])
        agree = st[have] == exp[have]
        odd = exp[have] != 0
        rep["stand"] = {"days": int(have.sum()), "agree": float(agree.mean()),
                        "odd_days": int(odd.sum()), "odd_agree": float(agree[odd].mean()) if odd.any() else None}
    # ----- daylight -----
    if sun.ok:
        n = sun.count(known.index)
        k = known[n > 0]
        if len(k):
            bad = np.array([sun.impossible([d], cc)[0] for d, cc in zip(k.index, k["country"])])
            rep["sun"] = {"days": int(len(k)), "false_reject": float((bad >= SUN_MIN).mean())}
    return rep


SUN_MIN = 2              # daylight records where the sun was down that rule a country out for a day


def away_margin(clock: Clock, days: pd.DatetimeIndex, countries) -> np.ndarray:
    """For each day: how much better it fits some clock 2+ hours from every clock of its country
    than the best clock of that country (log-likelihood; NaN when the day shows no rhythm)."""
    L = np.stack([clock.ll(days, np.full(len(days), o)) for o in OFFSETS], axis=1)
    use = clock.usable(days, OFFSETS[L.argmax(1)])
    out = np.full(len(days), np.nan)
    for i, (d, cc) in enumerate(zip(days, countries)):
        offs = country_offsets(cc, d) if isinstance(cc, str) else set()
        if not offs or not use[i]:
            continue
        own = [int(np.argmin(np.abs(OFFSETS - round(o)))) for o in offs]
        rivals = [j for j, r in enumerate(OFFSETS) if min(abs(r - o) for o in offs) >= MIN_GAP_H]
        if rivals:
            out[i] = L[i, rivals].max() - L[i, own].max()
    return out


def _away_runs(clock: Clock, gap: pd.DatetimeIndex, cc: str, th: float, min_run: int = 3) -> np.ndarray:
    """Days in runs of ``min_run``+ that each clearly look lived on a clock that isn't ``cc``'s."""
    m = away_margin(clock, gap, [cc] * len(gap))
    hit = np.nan_to_num(m, nan=-np.inf) > th
    out = np.zeros(len(gap), dtype=bool)
    i = 0
    while i < len(gap):
        if hit[i]:
            j = i
            while j < len(gap) and hit[j]:
                j += 1
            if j - i >= min_run:
                out[i:j] = True
            i = j
        else:
            i += 1
    return out


def flags(rep: dict) -> dict:
    s = rep.get("stand") or {}
    sn = rep.get("sun") or {}
    return {"rhythm": rep.get("threshold") is not None,
            "free": rep.get("free_lead") is not None,
            "away": rep.get("away_th") is not None,
            "stand": bool(s.get("odd_days", 0) >= 5 and (s.get("odd_agree") or 0) >= 0.95 and s.get("agree", 0) >= 0.95),
            "sun": bool(sn.get("days", 0) >= 30 and sn.get("false_reject", 1) <= 0.01)}


def _neighbour_offset(known_all: pd.DataFrame, cc: str, day: pd.Timestamp, side_tz) -> float | None:
    """UTC offset of the place on one side of a gap: its own time zone if recorded, else the
    country's only offset, else the zone you were last recorded in for that country."""
    if isinstance(side_tz, str):
        o = tz_offset(side_tz, day)
        if o is not None:
            return o
    offs = country_offsets(cc, day)
    if len(offs) == 1:
        return next(iter(offs))
    k = known_all[known_all["country"] == cc]
    if len(k):
        near = k.index[np.argmin(np.abs((k.index - day).days))]
        return tz_offset(k.loc[near, "tz"], day)
    return None


def fill(data, known: pd.DataFrame | None = None) -> tuple[int, dict]:
    """Place unknown days between two recorded countries, and mark days that can't have been
    in the country around them. Uses only the signals that passed ``validate`` on your own days:

    - stand hours whose minute fits one side's clock and not the other;
    - daylight logged when the sun was down in one side and up in the other;
    - the rhythm of your day, when the two clocks differ by 2+ hours.

    Returns (days placed, test report). Also stores each day's freely read clock in ``data.clock``
    and the countries ruled out per day in ``data.not_here``."""
    clock, sun = Clock(data), Sun(data)
    if data.places.empty or not (clock.ok or sun.ok or not clock.stand.empty):
        return 0, {"days": 0}
    known = _known(data) if known is None else known
    rep = validate(clock, sun, known)
    F = flags(rep)
    rep["used"] = F
    allk = data.places[data.places["tz"].notna()] if "tz" in data.places else data.places.iloc[0:0]

    days = data.daily.index
    if len(days):
        cols = {"stand_minute": clock.stand_on(days), "daylight": sun.count(days)}
        if clock.ok and clock.q is not None:
            best, lead, _ = clock.free(days)
            cols.update(offset=best, lead=lead, usable=clock.usable(days, best))
        data.clock = pd.DataFrame(cols, index=days)

    direct = data.places["country"].reindex(days)
    tzs = data.places["tz"].reindex(days) if "tz" in data.places else pd.Series(index=days, dtype=object)
    miss = direct.isna()
    run_id = (miss != miss.shift()).cumsum()
    th = rep.get("threshold")
    filled, ruled_out = 0, {}
    for _, idx in direct[miss].groupby(run_id[miss]).groups.items():
        gap = pd.DatetimeIndex(idx)
        before = direct[:gap[0] - pd.Timedelta(days=1)].dropna()
        after = direct[gap[-1] + pd.Timedelta(days=1):].dropna()
        ca = before.iat[-1] if len(before) else None
        cb = after.iat[0] if len(after) else None
        sides = [c for c in dict.fromkeys([ca, cb]) if c]
        if not sides:
            continue
        side_tz = {ca: tzs.get(before.index[-1]) if len(before) else None, cb: tzs.get(after.index[0]) if len(after) else None}
        off = {c: np.array([_neighbour_offset(allk, c, d, side_tz.get(c)) for d in gap], dtype=float) for c in sides}
        st = clock.stand_on(gap)
        # what each signal says about each side, day by day: True fits, False ruled out, None no evidence
        fits = {c: [None] * len(gap) for c in sides}
        why = {c: [""] * len(gap) for c in sides}
        for c in sides:
            imp = sun.impossible(gap, c) if F["sun"] else np.zeros(len(gap), dtype=int)
            gone = _away_runs(clock, gap, c, rep["away_th"]) if F["away"] and clock.ok else np.zeros(len(gap), dtype=bool)
            for i in range(len(gap)):
                f = stand_fits(st[i], country_offsets(c, gap[i]) | ({off[c][i]} if not np.isnan(off[c][i]) else set()), F["stand"])
                if f is False:
                    fits[c][i], why[c][i] = False, "stand"
                elif imp[i] >= SUN_MIN:
                    fits[c][i], why[c][i] = False, "sun"
                elif gone[i]:
                    fits[c][i], why[c][i] = False, "rhythm"
                elif f is True and st[i] != 0:          # :00 fits every whole-hour clock, so it confirms nothing
                    fits[c][i], why[c][i] = True, "stand"
        for i, d in enumerate(gap):
            out = [c for c in sides if fits[c][i] is False]
            if out:
                ruled_out[d] = ",".join(out)
        if ca is None or cb is None or ca == cb:
            continue
        oa, ob = off[ca], off[cb]
        if np.isnan(oa).any() or np.isnan(ob).any():
            continue
        e = np.zeros(len(gap))
        how = [""] * len(gap)
        if th is not None and clock.ok:
            far = np.abs(oa - ob) >= MIN_GAP_H
            use = far & (clock.usable(gap, oa) | clock.usable(gap, ob))
            diff = clock.ll(gap, oa) - clock.ll(gap, ob)
            e[use] = diff[use]
            how = ["rhythm" if u else "" for u in use]
        stranger = np.zeros(len(gap), dtype=bool)
        for i in range(len(gap)):
            fa, fb = fits[ca][i], fits[cb][i]
            if fa is False and fb is False:
                stranger[i] = True                     # a third place you didn't record
            elif fa is False:
                e[i], how[i] = -1e3, why[ca][i]
            elif fb is False:
                e[i], how[i] = 1e3, why[cb][i]
        if th is not None and clock.ok:
            _, _, fmax = clock.free(gap)
            ok_r = clock.usable(gap, oa)
            stranger |= ok_r & (np.maximum(clock.ll(gap, oa), clock.ll(gap, ob)) < fmax - 2 * th) & (np.abs(e) < 1e3)
        thr = th if th is not None else 1.0
        # one move from the place before to the place after: score(k) = evidence for "days before k
        # were in the first place, the rest in the second"; a day is placed only when every way of
        # placing it the other way scores clearly worse
        score = np.concatenate([[0.0], np.cumsum(e)])
        for i in range(len(gap)):
            if stranger[max(0, i - 1): i + 2].any():
                continue
            lead = score[i + 1:].max() - score[: i + 1].max()
            if abs(lead) <= thr or (e[i] == 0 and not _flanked(e, i)):
                continue
            cc = ca if lead > 0 else cb
            if fits[cc][i] is False:
                continue
            text = {"stand": "watch’s hour marks ruled out the other side", "sun": "daylight ruled out the other side",
                    "rhythm": "daily rhythm matched " + ("the place before" if lead > 0 else "the place after")}.get(how[i])
            data.places.loc[gap[i], ["country", "tz", "how"]] = [cc, None, text or "between days placed by their clock"]
            ruled_out.pop(gap[i], None)
            filled += 1
    data.places = data.places.sort_index()
    data.not_here = pd.Series(ruled_out, dtype=object).sort_index()
    rep["ruled_out"] = int(len(ruled_out))
    data.clock_report = rep
    return filled, rep


def _flanked(e: np.ndarray, i: int) -> bool:
    """A day with no evidence of its own may follow the days around it only if both sides have evidence."""
    left = np.flatnonzero(e[:i] != 0)
    right = np.flatnonzero(e[i + 1:] != 0)
    return len(left) > 0 and len(right) > 0 and np.sign(e[left[-1]]) == np.sign(e[i + 1 + right[0]])


def describe(rep: dict) -> str | None:
    if not rep or not rep.get("days"):
        return None
    F = rep.get("used") or flags(rep)
    parts = []
    if rep.get("threshold") is not None:
        parts.append(f"your daily rhythm picked the right clock {rep['precision']:.0%} of the time it was sure "
                     f"({rep['coverage']:.0%} of {rep.get('rhythm_days', 0)} days)")
    elif rep.get("rhythm_days"):
        parts.append(f"your daily rhythm wasn't reliable enough to tell places apart ({rep['rhythm_days']} days), so it isn't used")
    s = rep.get("stand")
    if s:
        parts.append(f"Apple Watch stand hours started on the local hour on {s['agree']:.0%} of {s['days']} days"
                     + (f" ({s['odd_agree']:.0%} of {s['odd_days']} in half-hour time zones)" if s.get("odd_days") else "")
                     + ("" if F["stand"] else "; minutes past the hour are used, whole hours aren't yet"))
    if rep.get("away_th") is not None:
        parts.append(f"a day looked clearly lived on another country's clock on {rep['away_false']:.1%} of known days (used in runs of 3+ days)")
    sn = rep.get("sun")
    if sn:
        parts.append(f"daylight was logged where the sun was down on {sn['false_reject']:.1%} of {sn['days']} days"
                     + ("" if F["sun"] else ", too often to rely on it"))
    return f"Clock check on {rep['days']} days with a known place: " + "; ".join(parts) + "."


def hint(data, start, end, before: str | None = None, after: str | None = None) -> dict | None:
    """What the evidence says about a stretch of days: which countries are still possible
    (from stand hours, daylight and, where it proved reliable, rhythm), whether the countries
    on either side are ruled out, and the UTC offset if it is pinned down."""
    C = data.clock
    if C is None or C.empty:
        return None
    rep = data.clock_report or {}
    F = rep.get("used") or {"stand": False, "sun": False, "free": False}
    days = C.loc[str(start):str(end)]
    if days.empty:
        return None
    if len(days) >= 4:
        days = days.iloc[1:-1]            # the first and last day are often spent travelling
        start, end = days.index[0], days.index[-1]
    a = pd.Timestamp(start)
    from .geo import _tables
    allcc = sorted({c for c in _tables()[0].values() if c} - UNINHABITED)
    cands = set(allcc)
    used = []
    # stand hours
    st = days["stand_minute"].dropna()
    stand_m = None
    if len(st):
        m = st.mode().iat[0]
        if (st == m).mean() >= 0.8 and (m != 0 or F["stand"]):
            cands = {c for c in cands if stand_fits(m, country_offsets(c, a), True)}
            used.append("stand")
            stand_m = int(m)
    # daylight
    if F["sun"] and days["daylight"].sum() > 0:
        from .sun import fits_days
        t0, t1, dd = Sun(data).records(start, end)
        if len(t0):
            cands = {c for c in cands if fits_days(t0, t1, dd, c)}
            used.append("sun")
    # rhythm, read freely (only when it proved itself)
    est = None
    if F["free"] and "lead" in days:
        good = days[days["usable"] & (days["lead"] > rep.get("free_lead", 1e9))]
        if len(good) >= max(1, 0.3 * len(days)):
            est = float(np.average(good["offset"], weights=good["lead"].clip(upper=30)))
            # one of the country's clocks must fit the rhythm and the stand hours together
            cands = {c for c in cands if any(abs(o - est) <= 2 and (stand_m is None or stand_minute_for(o) == stand_m)
                                             for o in country_offsets(c, a))}
            used.append("rhythm")
    nh = data.not_here.reindex(days.index).dropna() if len(data.not_here) else pd.Series(dtype=object)
    if len(nh) >= 0.5 * len(days):
        ruled = set.intersection(*[set(str(x).split(",")) for x in nh])
        cands -= ruled
        used.append("ruled")
    if not used:
        return None
    seen = set(data.places["country"].dropna().unique()) if not data.places.empty else set()

    def dist(c):
        return min((abs(o - est) for o in country_offsets(c, a)), default=99) if est is not None else 0
    sides_ll = [_centre(c) for c in (before, after) if c and _centre(c)]

    def km(c):           # nearest to the countries on either side of the gap
        p = _centre(c)
        if not p or not sides_ll:
            return 1e9
        return min(_gc(p, q) for q in sides_ll)
    order = sorted(cands, key=lambda c: (c not in seen, dist(c) > 1, km(c), c))   # recorded, on your clock, nearby
    sides = [c for c in (before, after) if c]
    away = bool(sides) and all(c not in cands for c in sides)
    def fitting(c):         # the clocks of a country that fit the clues (a country can have several)
        return {o for o in country_offsets(c, a)
                if (stand_m is None or stand_minute_for(o) == stand_m) and (est is None or abs(o - est) <= 2)}
    offs = sorted({o for c in cands for o in fitting(c)})
    fit_side = next((c for c in sides if c in cands), None)
    seen_offs = sorted({o for c in cands & seen for o in fitting(c)})
    if fit_side and len(country_offsets(fit_side, a)) == 1:
        label = fmt_offset(next(iter(country_offsets(fit_side, a))))
    elif len(seen_offs) == 1:
        label = fmt_offset(seen_offs[0])
    elif 1 <= len(offs) <= 3:
        label = " or ".join(fmt_offset(o) for o in offs)
    elif est is not None and 1 <= len(near := [o for o in offs if abs(o - est) <= 1]) <= 3:
        label = " or ".join(fmt_offset(o) for o in near)
    elif offs and offs[-1] - offs[0] <= 3:
        label = f"{fmt_offset(offs[0])} to {fmt_offset(offs[-1])}"
    elif est is not None:
        label = f"about {fmt_offset(round(est))}"
    else:
        label = None
    # the clues positively point at a country on either side (not just "don't rule it out")
    confirms = bool(fit_side) and ((stand_m not in (None, 0)) or len(cands) <= 5)
    return {"label": label, "away": away, "guess": [str(c) for c in order[:5]], "n_possible": len(cands),
            "evidence": used, "exact": "stand" in used and len(offs) == 1, "confirms": confirms}


@lru_cache(maxsize=None)
def _area(cc: str) -> float:
    """Rough size of a country (bounding boxes of its land), to rank equally likely guesses."""
    from .geo import _borders
    return sum((x1 - x0) * (y1 - y0) for c, hole, _, _, x0, x1, y0, y1 in _borders() if c == cc and not hole)


UNINHABITED = {"AQ", "BV", "HM", "TF", "GS", "UM", "IO", "PN"}


@lru_cache(maxsize=None)
def _centre(cc: str):
    """A rough centre of a country's main land (its largest ring), as (lat, lon)."""
    from .geo import _borders
    best = None
    for c, hole, xs, ys, x0, x1, y0, y1 in _borders():
        if c == cc and not hole and (best is None or (x1 - x0) * (y1 - y0) > best[0]):
            best = ((x1 - x0) * (y1 - y0), float(ys.mean()), float(xs.mean()))
    return best[1:] if best else None


def _gc(p, q) -> float:
    la1, lo1, la2, lo2 = map(np.radians, (p[0], p[1], q[0], q[1]))
    h = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return float(6371 * 2 * np.arcsin(np.sqrt(min(1.0, h))))
