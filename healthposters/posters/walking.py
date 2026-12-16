"""How I walk: walking speed, stride, balance and stairs over the years, from the iPhone's walking measures."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .base import ACC, INK, LINE, PANEL, SUB, Poster, esc, page, ramp, register, svg, tip

GOOD = "#2F6B55"
STRIP = ["#EAE3D5", "#E9C9A6", "#DE9A6C", "#C9643A", "#7E2F12"]
TYPICAL = {"mph": (2.5, 3.3), "km/h": (4.0, 5.3)}   # common walking speeds for healthy adults
MIN_MONTH_DAYS = 15               # a month needs this many days to be "fastest" or "slowest" (so a half-finished month isn't)


def _units(opts):
    imp = opts.units == "imperial"
    return {
        "speed": (1 / 1.609344, "mph", "{:.2f}") if imp else (1.0, "km/h", "{:.1f}"),
        "len": (1 / 2.54, "in", "{:.1f}") if imp else (1.0, "cm", "{:.0f}"),
        "stair": (1 / 0.3048, "ft/s", "{:.2f}") if imp else (1.0, "m/s", "{:.2f}"),
    }


def _monthly(s: pd.Series, min_days: int = 5, stat: str = "median") -> pd.Series:
    g = s.dropna().resample("MS")
    m = getattr(g, stat)()
    return m[g.count() >= min_days]


def _pace_adjusted_hr(D: pd.DataFrame):
    """Walking heart rate as if every walk were at your usual pace, so a brisker year doesn't look like a less fit one.
    Returns (series, usual pace in km/h) or (raw series, None) when there isn't enough speed data alongside."""
    hr = D.walking_hr.dropna() if "walking_hr" in D else pd.Series(dtype=float)
    if "walk_speed_kmh" not in D:
        return hr, None
    both = D[["walking_hr", "walk_speed_kmh"]].dropna()
    if len(both) < 30 or both.walk_speed_kmh.std() < 0.05:
        return hr, None
    slope = float(np.clip(np.polyfit(both.walk_speed_kmh, both.walking_hr, 1)[0], 0, 30))
    usual = float(both.walk_speed_kmh.median())
    return both.walking_hr - slope * (both.walk_speed_kmh - usual), usual


@register
class Walking(Poster):
    id = "walking"
    title = "How I walk"
    description = "Walking speed, stride, balance and stairs over the years: some of the clearest signs of how a body is doing."
    group = "Fitness"

    @classmethod
    def available(cls, data):
        D = data.daily
        ok = "walk_speed_kmh" in D and D.walk_speed_kmh.notna().sum() >= 60
        return ok, "Needs two months of walking speed measured by an iPhone (Apple Health)."

    # ------------------------------------------------------------ pieces
    @classmethod
    def _hero(cls, spd: pd.Series, u, opts) -> str:
        k, unit, fmt = u["speed"]
        s = spd * k
        w, h, ml, mb, mt = 736, 270, 34, 22, 14
        x0, x1 = s.index.min(), s.index.max() + pd.Timedelta(days=1)
        X = lambda t: ml + (t - x0) / (x1 - x0) * (w - ml - 8)
        typ = TYPICAL[unit]
        lo = min(np.nanpercentile(s, 1), typ[0]) * 0.95
        hi = max(np.nanpercentile(s, 99), typ[1] * 1.06)
        Y = lambda v: mt + (hi - min(max(v, lo), hi)) / (hi - lo) * (h - mt - mb)
        g = (f'<rect x="{ml}" y="{Y(typ[1]):.1f}" width="{w - ml - 8}" height="{Y(typ[0]) - Y(typ[1]):.1f}" fill="{PANEL}"/>'
             f'<text x="{ml + 6}" y="{Y(typ[1]) - 5:.1f}" font-size="9" fill="{SUB}" stroke="#F4F0E8" stroke-width="3" paint-order="stroke">'
             f'shaded: common for healthy adults, {typ[0]:g}–{typ[1]:g} {unit}</text>')
        step = 0.5 if unit == "mph" else 1.0
        v = np.ceil(lo / step) * step
        while v <= hi:
            g += f'<text x="{ml - 6}" y="{Y(v) + 3:.1f}" text-anchor="end" font-size="9" fill="{SUB}">{v:g}</text>'
            v += step
        for y in range(x0.year + 1, x1.year + 1):
            t = pd.Timestamp(y, 1, 1)
            if x0 < t < x1:
                g += f'<path d="M{X(t):.1f} {mt}V{h - mb}" stroke="{LINE}"/><text x="{X(t) + 3:.1f}" y="{h - 6}" font-size="9.5" fill="{SUB}">{y}</text>'
        g += "".join(f'<circle cx="{X(t):.1f}" cy="{Y(v):.1f}" r="1.3" fill="{INK}" opacity=".16"/>' for t, v in s.items())
        roll = s.rolling("60D", min_periods=10)
        r, q1, q3 = roll.median().dropna(), roll.quantile(.25).dropna(), roll.quantile(.75).dropna()
        if len(r) > 1:
            band = " ".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in q3.items()) + " " + " ".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in q1[::-1].items())
            g += f'<polygon points="{band}" fill="{ACC}" opacity=".16"/>'
            g += f'<polyline points="{" ".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in r.items())}" fill="none" stroke="{ACC}" stroke-width="2.2"/>'
        m = _monthly(s, MIN_MONTH_DAYS)
        if len(m) >= 3:
            for t, word, dy in ((m.idxmax(), "Fastest", -10), (m.idxmin(), "Slowest", 18)):
                mid = t + pd.Timedelta(days=15)
                yv = r.asof(mid) if len(r) and mid >= r.index[0] else m[t]
                x, y = X(min(mid, s.index.max())), Y(yv)
                an, dx = ("end", -6) if x > w * 0.7 else ("start", 6)
                g += (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{INK}"/><text x="{x + dx:.1f}" y="{y + dy:.1f}" text-anchor="{an}" '
                      f'font-size="10.5" font-weight="600" fill="{INK}" stroke="#F4F0E8" stroke-width="3" paint-order="stroke">'
                      f'{word} month: {t:%b %Y}, {fmt.format(m[t])} {unit}</text>')
        if opts.interactive:
            mm = s.resample("MS")
            for t, v in mm.median().dropna().items():
                a, b = X(max(t, x0)), X(min(t + pd.offsets.MonthBegin(1), x1))
                g += (f'<rect x="{a:.1f}" y="{mt}" width="{max(b - a, 1):.1f}" height="{h - mt - mb}" fill="transparent"'
                      f'{tip(f"{t:%B %Y}|Median {fmt.format(v)} {unit}|{int(mm.count()[t])} days measured", day=t)}/>')
        return (f'<div><div style="display:flex;justify-content:space-between;align-items:baseline">'
                f'<div style="font-size:13px;font-weight:700">Walking speed</div>'
                f'<div style="font-size:10.5px;color:{SUB}">each dot a day · line: two-month median · band: the middle half of days</div></div>'
                + svg(w, h, g, "Walking speed over time") + "</div>")

    @staticmethod
    def _card(title, s, k, unit, fmt, better, note, typical=None, stat="median") -> str:
        s = s.dropna() * k
        mo = _monthly(s, stat=stat)
        if len(mo) < 3 or len(s) < 20:
            return ""
        end, start = s.index.max(), s.index.min()
        now = getattr(s[s.index > end - pd.Timedelta(days=90)], stat)()
        first = getattr(s[s.index < start + pd.Timedelta(days=365)], stat)()
        dv = now - first
        steady = abs(dv) < 0.25 * (mo.std() or 1e-9) or (end - start).days < 400
        if steady:
            change, col = ("steady since " + str(start.year)) if (end - start).days >= 400 else "", SUB
        else:
            good = (dv > 0) == (better > 0)
            change, col = f'{"▲" if dv > 0 else "▼"} {fmt.format(abs(dv))} since {start.year}', GOOD if good else ACC
        cw, chh = 196, 64
        lo, hi = np.nanpercentile(mo, 2), np.nanpercentile(mo, 98)
        pad = (hi - lo) * .25 or abs(hi) * .05 or 1
        lo, hi = lo - pad, hi + pad
        XX = lambda i: i / (len(mo) - 1) * cw
        YY = lambda v: min(max((hi - v) / (hi - lo) * chh, -2), chh + 2)
        g = ""
        if typical:
            a, b = YY(typical[1]), YY(typical[0])
            if b - a > 1:
                g += f'<rect x="0" y="{a:.1f}" width="{cw}" height="{b - a:.1f}" fill="{PANEL}"/>'
        g += f'<polyline points="{" ".join(f"{XX(i):.1f},{YY(v):.1f}" for i, v in enumerate(mo))}" fill="none" stroke="{INK}" stroke-width="1.5"/>'
        g += f'<circle cx="{XX(len(mo) - 1):.1f}" cy="{YY(mo.iloc[-1]):.1f}" r="3" fill="{ACC}"/>'
        return (f'<div style="background:#FBF8F2;border:1px solid {LINE};border-radius:8px;padding:12px 13px 10px;display:flex;flex-direction:column;gap:5px">'
                f'<div style="font-size:11.5px;font-weight:700">{esc(title)}</div>'
                f'<div style="display:flex;align-items:baseline;gap:6px;flex-wrap:wrap"><span style="font-size:26px;font-weight:700;letter-spacing:-.02em">{fmt.format(now)}</span>'
                f'<span style="font-size:11px;color:{SUB}">{esc(unit)}</span>'
                f'<span style="margin-left:auto;font-size:10.5px;font-weight:600;color:{col}">{change}</span></div>'
                + svg(cw, chh, g, title) + f'<div style="font-size:9.5px;color:{SUB};line-height:1.35">{note}</div></div>')

    @classmethod
    def _cards(cls, D, u) -> str:
        has = lambda c: c in D and D[c].notna().sum() >= 20
        out = []
        if has("step_len_cm"):
            k, unit, fmt = u["len"]
            out.append(cls._card("Step length", D.step_len_cm, k, unit, fmt, 1, "Longer strides usually come with stronger legs and hips."))
        if has("double_support_pct"):
            out.append(cls._card("Both feet on the ground", D.double_support_pct, 1, "% of a step", "{:.1f}", -1,
                                 "Less is steadier. Typical is 20–40%.", (20, 40)))
        if has("steadiness_pct"):
            out.append(cls._card("Walking steadiness", D.steadiness_pct, 1, "%", "{:.0f}", 1,
                                 "Apple’s estimate of how steady you are on your feet, from how you walk."))
        if has("asymmetry_pct"):
            out.append(cls._card("Uneven steps", D.asymmetry_pct, 1, "%", "{:.1f}", -1,
                                 "How much one leg’s step timing differs from the other’s, on average. Lower is more even.", stat="mean"))
        if has("stair_up_ms"):
            k, unit, fmt = u["stair"]
            out.append(cls._card("Climbing stairs", D.stair_up_ms, k, unit + " up", fmt, 1, "Stair speed is a quick read of leg power."))
        if has("walking_hr") and len(out) < 6:
            hr, usual = _pace_adjusted_hr(D)
            if usual is not None:
                k, unit, fmt = u["speed"]
                note = f"Adjusted to your usual pace of {fmt.format(usual * k)} {unit}. Lower at the same pace means a fitter heart."
                out.append(cls._card("Heart rate on walks", hr, 1, "bpm", "{:.0f}", -1, note))
            else:
                out.append(cls._card("Heart rate on walks", hr, 1, "bpm", "{:.0f}", -1, "Average heart rate while walking."))
        if has("stair_down_ms") and len([c for c in out if c]) < 6:
            k, unit, fmt = u["stair"]
            out.append(cls._card("Going down stairs", D.stair_down_ms, k, unit + " down", fmt, 1, "Quick, sure steps down need balance as well as strength."))
        out = [c for c in out if c][:6]
        if not out:
            return ""
        return f'<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px">{"".join(out)}</div>'

    @classmethod
    def _strip(cls, spd: pd.Series, u, opts, room: float) -> str:
        k, unit, fmt = u["speed"]
        s = spd * k
        years = sorted(set(s.index.year))[-8:]
        s = s[s.index.year >= years[0]]
        rowh = max(9.0, min(19.0, room / len(years)))
        cell = (736 - 30) / 366
        lo, hi = np.nanpercentile(s, 5), np.nanpercentile(s, 95)
        g = ""
        for i, y in enumerate(years):
            g += f'<text x="0" y="{i * rowh + rowh / 2 + 3:.1f}" font-size="9" fill="{SUB}">{y}</text>'
            for t, v in s[s.index.year == y].items():
                g += (f'<rect x="{30 + (t.dayofyear - 1) * cell:.2f}" y="{i * rowh:.1f}" width="{cell + .2:.2f}" height="{rowh - 2:.1f}" '
                      f'fill="{ramp((v - lo) / (hi - lo or 1), STRIP)}"'
                      + (tip(f"{t:%a %d %b %Y}|{fmt.format(v)} {unit}", day=t) if opts.interactive else "") + "/>")
        for j, lab in enumerate("JFMAMJJASOND"):
            g += f'<text x="{30 + (pd.Timestamp(2021, j + 1, 1).dayofyear - 1) * cell:.1f}" y="{len(years) * rowh + 9:.1f}" font-size="8.5" fill="{SUB}">{lab}</text>'
        leg = "".join(f'<i style="display:inline-block;width:18px;height:8px;background:{c}"></i>' for c in STRIP)
        return (f'<div><div style="display:flex;justify-content:space-between;align-items:baseline">'
                f'<div style="font-size:13px;font-weight:700">Every day, how briskly</div>'
                f'<div style="font-size:10px;color:{SUB};display:flex;align-items:center;gap:6px">'
                f'slower ({fmt.format(lo)}) {leg} faster ({fmt.format(hi)} {unit})</div></div>'
                + svg(736, len(years) * rowh + 12, g, "Walking speed, day by day") + "</div>")

    # ------------------------------------------------------------ page
    @classmethod
    def render(cls, data, opts):
        D = data.daily
        u = _units(opts)
        spd = D.walk_speed_kmh.dropna()
        cards = cls._cards(D, u)
        n_cards = cards.count("<svg")
        room = 400 - 175 * ((n_cards + 2) // 3) + (175 if n_cards == 0 else 0)
        body = cls._hero(spd, u, opts) + cards + cls._strip(spd, u, opts, max(room, 110))
        y0, y1 = spd.index.min().year, spd.index.max().year
        span = (spd.index.max() - spd.index.min()).days / 365.25
        when = f"{round(span)} years" if span >= 1.5 else ("A year" if span >= 0.9 else "Months")
        sub = f"{when} of the way I move. Speed, stride and balance are some of the clearest signs of how a body is doing."
        foot = ("Measured by iPhone while walking with it in a pocket or bag (walking speed, step length, double support, asymmetry, "
                "steadiness and stair speed) and by Apple Watch (walking heart rate). Each card’s big number is the last 90 days; "
                "the arrow compares it with the first year, green when that is the healthier direction. Typical ranges are general "
                "guidance for adults, not a diagnosis.")
        return [("walking", page(opts.kicker(f"Walking health · {y0}–{y1}" if y1 > y0 else f"Walking health · {y0}"),
                                 "How I walk", sub, body, foot, gap=16))]
