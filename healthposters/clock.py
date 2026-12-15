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
Nepal (UTC+5:45) at a quarter past. That is used when the same test shows it
holds on your own days in such zones.
"""
from __future__ import annotations

from functools import lru_cache
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ACTIVE_STEPS = 30        # steps in an hour that count as up and about
ASLEEP_MIN = 30          # minutes asleep in an hour that count as asleep
MIN_HOURS = 20           # hours of the local day the data must cover
MIN_ACTIVE = 3           # active hours a day needs to show a rhythm
MIN_GAP_H = 2.0          # clocks closer than this can't be told apart
TARGET = 0.98            # share of known days the clock must get right
MIN_TEST_DAYS = 60
OFFSETS = np.arange(-12, 15)   # whole-hour offsets tried when reading a day freely


@lru_cache(maxsize=None)
def tz_offset(tz: str, day: pd.Timestamp) -> float | None:
    try:
        return ZoneInfo(tz).utcoffset((pd.Timestamp(day) + pd.Timedelta(hours=12)).to_pydatetime()).total_seconds() / 3600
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
    """Hour-by-hour activity and sleep in UTC, read against a person's usual day."""

    def __init__(self, data):
        sh, sl = data.steps_hourly, data.sleep_hourly
        idx = [x.index for x in (sh, sl) if not x.empty]
        self.ok = bool(idx) and not sh.empty
        if not self.ok:
            return
        lo = min(i.min() for i in idx) - pd.Timedelta(days=2)
        hi = max(i.max() for i in idx) + pd.Timedelta(days=2)
        self.base = lo
        n = (hi - lo).days + 1
        self.act = np.zeros(n * 24, dtype=bool)
        self.pres = np.zeros(n * 24, dtype=bool)
        rows = ((sh.index - lo).days.to_numpy()[:, None] * 24 + np.arange(24)).ravel()
        vals = sh.reindex(columns=range(24)).to_numpy(dtype=float).ravel()
        self.pres[rows] = True                       # a day with any step records covers all its hours
        self.act[rows] = np.nan_to_num(vals) >= ACTIVE_STEPS
        self.slp = np.zeros(n * 24, dtype=bool)
        self.spres = np.zeros(n * 24, dtype=bool)
        if not sl.empty:
            rows = ((sl.index - lo).days.to_numpy()[:, None] * 24 + np.arange(24)).ravel()
            self.slp[rows] = sl.reindex(columns=range(24)).to_numpy(dtype=float).ravel() >= ASLEEP_MIN
            self.spres[rows] = True
        st = data.stand_minute
        self.stand = st[(st["n"] >= 6) & (st["share"] >= 0.8)]["minute"] if not st.empty else pd.Series(dtype=float)
        self.q = None

    # ----- features -----
    def _take(self, days: pd.DatetimeIndex, offs: np.ndarray):
        t0 = (days - self.base).days.to_numpy() * 24 - np.round(offs).astype(int)
        ix = t0[:, None] + np.arange(24)
        ok = (ix >= 0) & (ix < len(self.act))
        ix = np.clip(ix, 0, len(self.act) - 1)
        pres = self.pres[ix] & ok
        sp = self.spres[ix] & ok
        return self.act[ix] & pres, pres, self.slp[ix] & sp, sp

    def usable(self, days, offs) -> np.ndarray:
        a, p, _, _ = self._take(days, offs)
        return (p.sum(1) >= MIN_HOURS) & (a.sum(1) >= MIN_ACTIVE)

    def fit(self, days: pd.DatetimeIndex, offs: np.ndarray):
        """Learn the usual local day (weekdays and weekends apart) from days whose clock is known."""
        a, p, s, sp = self._take(days, offs)
        we = np.asarray(days.weekday >= 5)
        q = {}
        for k, m in (("wd", ~we), ("we", we)):
            if m.sum() < 10:
                m = np.ones_like(we)
            q[k] = ((a[m].sum(0) + 1) / (p[m].sum(0) + 2), (s[m].sum(0) + 1) / (sp[m].sum(0) + 2))
        self.q = {k: (np.clip(x, 0.03, 0.97), np.clip(y, 0.03, 0.97)) for k, (x, y) in q.items()}

    def ll(self, days: pd.DatetimeIndex, offs) -> np.ndarray:
        """How well each day fits its usual rhythm if lived at the given UTC offset (log-likelihood)."""
        offs = np.broadcast_to(np.asarray(offs, dtype=float), (len(days),))
        a, p, s, sp = self._take(days, offs)
        we = np.asarray(days.weekday >= 5)[:, None]
        qa = np.where(we, self.q["we"][0], self.q["wd"][0])
        qs = np.where(we, self.q["we"][1], self.q["wd"][1])
        la = np.where(a, np.log(qa), np.log1p(-qa)) * p
        ls = np.where(s, np.log(qs), np.log1p(-qs)) * sp
        return la.sum(1) + ls.sum(1)

    def free(self, days: pd.DatetimeIndex):
        """Best whole-hour offset for each day, and its lead over the next best more than 2 h away."""
        L = np.stack([self.ll(days, np.full(len(days), o)) for o in OFFSETS], axis=1)
        best = L.argmax(1)
        far = np.abs(OFFSETS[None, :] - OFFSETS[best][:, None]) > 2
        lead = L.max(1) - np.where(far, L, -np.inf).max(1)
        return OFFSETS[best].astype(float), lead, L.max(1)

    def stand_on(self, days) -> pd.Series:
        return self.stand.reindex(days)


def _known(data) -> pd.DataFrame:
    """Days with a recorded time zone (not filled in), with their UTC offset; travel days left out."""
    pl = data.places
    if pl.empty or "tz" not in pl:
        return pd.DataFrame(columns=["tz", "off"])
    k = pl[pl["tz"].notna()][["tz", "country"]].copy()
    k["off"] = [tz_offset(z, d) for z, d in zip(k["tz"], k.index)]
    k = k[k["off"].notna()]
    prev, nxt = k["off"].shift(1), k["off"].shift(-1)
    steady = (prev.isna() | (prev == k["off"])) & (nxt.isna() | (nxt == k["off"]))
    return k[steady]


def validate(clock: Clock, known: pd.DataFrame) -> dict:
    """Test the clock on known days: learn the usual day from half of them, then for each
    day in the other half compare its true offset with every other offset you've lived in
    (2+ hours away). Picks the smallest lead that is right ``TARGET`` of the time."""
    rep = {"days": 0, "threshold": None, "precision": None, "coverage": None, "stand": None}
    if not clock.ok or len(known) < MIN_TEST_DAYS:
        return rep
    days = pd.DatetimeIndex(known.index)
    offs = known["off"].to_numpy(dtype=float)
    use = clock.usable(days, offs)
    days, offs = days[use], offs[use]
    rep["days"] = int(len(days))
    lived = np.unique(np.round(offs * 4) / 4)
    if len(days) < MIN_TEST_DAYS:
        return rep
    fold = (days.isocalendar().week.to_numpy() % 2).astype(bool)
    margins = []
    for f in (False, True):
        tr, te = fold != f, fold == f
        if tr.sum() < 30 or te.sum() == 0:
            continue
        clock.fit(days[tr], offs[tr])
        lt = clock.ll(days[te], offs[te])
        rivals = list(lived) + [o for o in (offs[te].mean() + 3, offs[te].mean() - 3, offs[te].mean() + 6, offs[te].mean() - 6)]
        for r in rivals:
            far = np.abs(offs[te] - r) >= MIN_GAP_H
            if far.any():
                margins.append(lt[far] - clock.ll(days[te][far], np.full(far.sum(), r)))
    clock.fit(days, offs)
    if margins:
        m = np.concatenate(margins)
        for th in (2, 3, 4, 5, 6, 8, 10, 12, 15, 20):
            right, wrong = (m > th).sum(), (m < -th).sum()
            # right often enough, and sure often enough to be worth using (a handful of lucky calls proves nothing)
            if right >= 50 and (right + wrong) >= 0.1 * len(m) and right / (right + wrong) >= TARGET:
                rep.update(threshold=float(th), precision=float(right / (right + wrong)),
                           coverage=float((right + wrong) / len(m)))
                break
    # stand hours: do they start on the local hour, on your own days in zones that aren't whole hours?
    st = clock.stand_on(pd.DatetimeIndex(known.index))
    have = st.notna()
    if have.any():
        exp = np.array([stand_minute_for(o) for o in known["off"]])
        agree = st[have].to_numpy() == exp[have.to_numpy()]
        odd = exp[have.to_numpy()] != 0
        rep["stand"] = {"days": int(have.sum()), "agree": float(agree.mean()),
                        "odd_days": int(odd.sum()), "odd_agree": float(agree[odd].mean()) if odd.any() else None}
    return rep


def _neighbour_offset(data, known_all: pd.DataFrame, cc: str, day: pd.Timestamp, side_tz: str | None):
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
    """Fill unknown days between two recorded countries whose clocks differ, from the
    rhythm of those days (and stand hours, where they prove reliable). Also stores each
    day's freely read clock in ``data.clock`` for hints. Returns (days filled, test report)."""
    clock = Clock(data)
    if not clock.ok or data.places.empty:
        return 0, {"days": 0}
    known = _known(data) if known is None else known
    rep = validate(clock, known)
    if clock.q is None:
        return 0, rep
    allk = data.places[data.places["tz"].notna()] if "tz" in data.places else data.places.iloc[0:0]
    allk = allk.assign(off=[tz_offset(z, d) for z, d in zip(allk["tz"], allk.index)])

    # every day's clock, read freely (for hints and the diagnose report)
    days = data.daily.index
    if len(days):
        best, lead, _ = clock.free(days)
        st = clock.stand_on(days)
        data.clock = pd.DataFrame({"offset": best, "lead": lead, "stand_minute": st.to_numpy(),
                                   "usable": clock.usable(days, best)}, index=days)

    th = rep.get("threshold")
    s = rep.get("stand") or {}
    stand_ok = bool(s.get("odd_days", 0) >= 5 and (s.get("odd_agree") or 0) >= 0.95 and s.get("agree", 0) >= 0.95)
    stand_seen = bool(s.get("days", 0) >= 30 and s.get("agree", 0) >= 0.95)
    rep["stand_used"] = stand_ok
    rep["rhythm_used"] = th is not None
    if th is None and not stand_ok:
        return 0, rep

    known_c = data.country_by_day()
    known_tz = data.country_by_day(col="tz") if "tz" in data.places else pd.Series(index=known_c.index, dtype=object)
    miss = known_c.isna()
    run_id = (miss != miss.shift()).cumsum()
    filled = 0
    for _, idx in known_c[miss].groupby(run_id[miss]).groups.items():
        a, b = idx.min(), idx.max()
        before = known_c[:a - pd.Timedelta(days=1)].dropna()
        after = known_c[b + pd.Timedelta(days=1):].dropna()
        if not len(before) or not len(after):
            continue
        ca, cb = before.iat[-1], after.iat[0]
        if ca == cb:
            continue
        gap = pd.DatetimeIndex(idx)
        oa = np.array([_neighbour_offset(data, allk, ca, d, known_tz.get(before.index[-1])) for d in gap], dtype=float)
        ob = np.array([_neighbour_offset(data, allk, cb, d, known_tz.get(after.index[0])) for d in gap], dtype=float)
        if np.isnan(oa).any() or np.isnan(ob).any():
            continue
        e = np.zeros(len(gap))
        how = [""] * len(gap)
        odd = np.zeros(len(gap), dtype=bool)        # stand hours that fit neither side
        if th is not None:
            far = np.abs(oa - ob) >= MIN_GAP_H
            ua, ub = clock.usable(gap, oa), clock.usable(gap, ob)
            diff = clock.ll(gap, oa) - clock.ll(gap, ob)
            use = far & (ua | ub)
            e[use] = diff[use]
        if stand_seen:
            # stand hours that fit neither side mean a third place; they pick a side only once proven
            st = clock.stand_on(gap).to_numpy(dtype=float)
            for i in range(len(gap)):
                if np.isnan(st[i]):
                    continue
                ma, mb = stand_minute_for(oa[i]) == st[i], stand_minute_for(ob[i]) == st[i]
                if ma != mb and stand_ok:
                    e[i] = 1e3 if ma else -1e3
                    how[i] = "stand"
                elif not ma:
                    odd[i] = True
        thr = th if th is not None else 1.0
        # a day that fits neither side (a third place you didn't record) breaks the chain
        if th is not None:
            fb, _, fmax = clock.free(gap)
            ua = clock.usable(gap, oa)
            stranger = ua & (np.maximum(clock.ll(gap, oa), clock.ll(gap, ob)) < fmax - 2 * th) & (np.array(how) != "stand")
        else:
            stranger = np.zeros(len(gap), dtype=bool)
        stranger |= odd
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
            if how[i] == "stand":
                why = f"watch’s hour marks ({fmt_offset(oa[i] if lead > 0 else ob[i])})"
            elif e[i] != 0:
                why = "daily rhythm matched " + ("the place before" if lead > 0 else "the place after")
            else:
                why = "between days placed by their rhythm"
            data.places.loc[gap[i], ["country", "tz", "how"]] = [cc, None, why]
            filled += 1
    data.places = data.places.sort_index()
    return filled, rep


def _flanked(e: np.ndarray, i: int) -> bool:
    """A day with no evidence of its own may follow the days around it only if both sides have evidence."""
    left = np.flatnonzero(e[:i] != 0)
    right = np.flatnonzero(e[i + 1:] != 0)
    return len(left) > 0 and len(right) > 0 and np.sign(e[left[-1]]) == np.sign(e[i + 1 + right[0]])


def describe(rep: dict) -> str | None:
    if not rep or not rep.get("days"):
        return None
    parts = []
    if rep.get("threshold") is not None:
        parts.append(f"tested on {rep['days']} days with a known place, your daily rhythm picked the right clock "
                     f"{rep['precision']:.0%} of the time it was sure ({rep['coverage']:.0%} of days)")
    else:
        parts.append(f"tested on {rep['days']} days with a known place, your daily rhythm wasn't reliable enough "
                     f"to tell places apart, so it wasn't used")
    s = rep.get("stand")
    if s and s.get("odd_days"):
        parts.append(f"Apple Watch stand hours matched the local hour on {s['odd_agree']:.0%} of {s['odd_days']} days in half-hour time zones"
                     + ("" if rep.get("stand_used") else ", not enough to use them"))
    return "Clock check: " + "; ".join(parts) + "."


def hint(data, start, end, before: str | None = None, after: str | None = None) -> dict | None:
    """What the clock says about a stretch of days: the UTC offset your days ran on, whether
    that differs from the countries on either side, and countries you've been to on that clock."""
    C = data.clock
    if C is None or C.empty:
        return None
    days = C.loc[str(start):str(end)]
    good = days[days["usable"] & (days["lead"] > 2)]
    if len(good) < max(1, 0.3 * len(days)):
        return None
    w = good["lead"].clip(upper=20)
    off = float(np.average(good["offset"], weights=w))     # days read as +5 and +6 average out near +5:30
    st = days["stand_minute"].dropna()
    exact = False
    if len(st) and (st == st.mode().iat[0]).mean() >= 0.8:
        frac = ((-st.mode().iat[0] / 60) % 1)        # minute past the UTC hour -> fraction of the offset
        cands = [k + frac for k in range(-13, 15)]
        near = min(cands, key=lambda c: abs(c - off))
        if abs(near - off) <= 1:
            off, exact = near, frac != 0
    a = pd.Timestamp(start)
    away = []
    for cc in (before, after):
        if cc:
            away.append(all(abs(o - off) >= MIN_GAP_H for o in country_offsets(cc, a)) if not exact
                        else all(abs(o - off) > 0.01 for o in country_offsets(cc, a)))
    # countries you've been recorded in whose clock (on these dates) matches
    seen = data.places["country"].dropna().unique() if not data.places.empty else []
    tol = 0.01 if exact else 2.0
    guess = sorted(cc for cc in seen if any(abs(o - off) <= tol for o in country_offsets(cc, a)))
    if not guess and exact:      # a half-hour clock narrows it to a few countries, even ones you were never recorded in
        from .geo import _tables
        allcc = sorted({c for c in _tables()[0].values() if c})
        guess = [cc for cc in allcc if any(abs(o - off) <= tol for o in country_offsets(cc, a))]
    if not exact:
        off = float(round(off))
    return {"offset": float(off), "label": fmt_offset(off) if exact else f"about {fmt_offset(off)}", "exact": bool(exact), "days": int(len(good)),
            "away": bool(away) and all(bool(x) for x in away), "guess": [str(g) for g in guess[:4]]}
