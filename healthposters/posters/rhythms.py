"""Rhythms: every night as a line, the week as a clock, years as tree rings, the inside of a night."""
from __future__ import annotations

from ..dates import when as fmt_when
import math

import numpy as np
import pandas as pd

from .. import metrics as M
from ..geo import REGION_COLORS, country_name, region
from ..model import METRICS
from .base import (BG, INK, LINE, NIGHT, NLINE, NSUB, SUB, WARM, Poster, esc, page, place_info, ramp, register, svg, tip)

STAGE_COLORS = {"deep": "#3D4FC4", "core": "#5EA6E8", "rem": "#C08BD6", "awake": "#FF7A45", "asleep": "#7FB0D9", "inbed": "#5B6870"}
STAGE_NAMES = {"deep": "Deep", "core": "Core", "rem": "REM", "awake": "Awake", "asleep": "Asleep", "inbed": "In bed"}
NEON = {"Americas": "#4FB39A", "Europe": "#FF7A45", "South Asia": "#F4C04E", "East & Southeast Asia": "#5EA6E8",
        "Middle East & Africa": "#C08BD6", "Oceania": "#E77BA0", "Unknown": "#5B6870"}
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _hour(h: float) -> str:
    h = int(h) % 24
    return {0: "midnight", 12: "noon"}.get(h, f"{h % 12}{'am' if h < 12 else 'pm'}")


# ---------------------------------------------------------------- a thousand nights
@register
class Nights(Poster):
    id = "nights"
    title = "A thousand nights"
    description = "Every night as one line from falling asleep to waking, a column per year: the texture of your sleep."
    group = "Sleep"

    @classmethod
    def available(cls, data):
        return (not data.nights.empty and len(data.nights) >= 30), "Needs at least 30 nights of sleep."

    @classmethod
    def params(cls, data):
        opts = [["length", "How long I slept"], ["weekday", "Weekends"]]
        if not data.sleep_segments.empty and data.sleep_segments.stage.isin(["deep", "rem", "core"]).any():
            opts.insert(1, ["stages", "Sleep stages"])
        if data.country_by_day(data.nights.index).notna().any():
            opts.append(["place", "Where I was"])
        return [{"key": "color", "label": "Colour by", "type": "select", "default": "length", "options": opts}]

    @classmethod
    def render(cls, data, opts):
        N = data.nights.dropna(subset=["onset_h", "wake_h"])
        mode = cls.p(data, opts, "color")
        years = sorted(set(N.index.year))[-8:]
        N = N[N.index.year >= years[0]]
        ny = len(years)
        gap = 14
        cw = (736 - gap * (ny - 1)) / ny
        h0, h1 = 19.0, 37.0               # 7pm to 1pm next day
        top, CH = 52, 760
        rh = CH / 366
        X = lambda i, h: i * (cw + gap) + (min(max(h, h0), h1) - h0) / (h1 - h0) * cw
        Y = lambda d: top + (d.dayofyear - 1) * rh
        paths: dict[str, list[str]] = {}
        places = data.country_by_day(N.index) if mode == "place" else None
        seg = data.sleep_segments if mode == "stages" else pd.DataFrame()
        segs_by = {k: v for k, v in seg.groupby("night")} if len(seg) else {}
        lo, hi = N.asleep_h.quantile(0.05), N.asleep_h.quantile(0.95)
        for d, r in N.iterrows():
            i = years.index(d.year); y = Y(d) + rh / 2
            if mode == "stages" and d in segs_by:
                sg = segs_by[d]
                xa = [X(i, v) for v in ((sg.t0 - d).dt.total_seconds() / 3600)]
                xb = [X(i, v) for v in ((sg.t1 - d).dt.total_seconds() / 3600)]
                for p0, p1, stg in zip(xa, xb, sg.stage):
                    if p1 - p0 >= 0.3:
                        paths.setdefault(STAGE_COLORS.get(stg, "#7FB0D9"), []).append(f"M{p0:.1f} {y:.1f}H{p1:.1f}")
                continue
            if mode == "weekday":
                col = "#FF7A45" if d.weekday() in (4, 5) else "#5EA6E8"
            elif mode == "place":
                c = places.get(d)
                col = NEON[region(c)] if isinstance(c, str) else NEON["Unknown"]
            elif mode == "stages":
                col = "#5B6870"
            else:
                col = ramp((r.asleep_h - lo) / max(hi - lo, 0.1), ["#FF7A45", "#F4C04E", "#C08BD6", "#5EA6E8", "#4FB39A"])
            paths.setdefault(col, []).append(f"M{X(i, r.onset_h):.1f} {y:.1f}H{X(i, r.wake_h):.1f}")
        g = ""
        for i, yv in enumerate(years):
            ox = i * (cw + gap)
            Ny = N[N.index.year == yv]
            g += (f'<text x="{ox:.1f}" y="14" font-size="15" font-weight="700" fill="#EEF0EA">{yv}</text>'
                  f'<text x="{ox:.1f}" y="27" font-size="8.5" fill="{NSUB}">{len(Ny)} nights · {Ny.asleep_h.median():.1f} h</text>'
                  f'<text x="{ox:.1f}" y="38" font-size="8.5" fill="{NSUB}">{M.clock(Ny.onset_h.median())} → {M.clock(Ny.wake_h.median())}</text>')
            for hh in (22, 26, 30, 34):
                g += f'<line x1="{X(i, hh):.1f}" x2="{X(i, hh):.1f}" y1="{top - 4}" y2="{top + CH:.1f}" stroke="{NLINE}" stroke-width="0.5"/>'
            for hh, lab in ((22, "10p"), (26, "2a"), (30, "6a"), (34, "10a")):
                g += f'<text x="{X(i, hh):.1f}" y="{top + CH + 11:.1f}" text-anchor="middle" font-size="7.5" fill="{NSUB}">{lab}</text>'
            for m in range(1, 13):
                yy = Y(pd.Timestamp(2021, m, 1))
                if i == 0:
                    g += f'<text x="-4" y="{yy + 6:.1f}" text-anchor="end" font-size="7.5" fill="{NSUB}">{"JFMAMJJASOND"[m - 1]}</text>'
        g += "".join(f'<path d="{"".join(v)}" stroke="{c}" stroke-width="{max(rh * 0.78, 0.9):.2f}" fill="none"/>' for c, v in paths.items())
        for i, yv in enumerate(years):
            Ny = N[N.index.year == yv]
            for h in (Ny.onset_h.median(), Ny.wake_h.median()):
                g += f'<line x1="{X(i, h):.1f}" x2="{X(i, h):.1f}" y1="{top - 2}" y2="{top + CH:.1f}" stroke="#EEF0EA" stroke-width="0.8" stroke-dasharray="1 3" opacity="0.7"/>'
        if opts.interactive:
            for d, r in N.iterrows():
                i = years.index(d.year)
                extra = "".join(f" | {STAGE_NAMES[k]} {r[f'{k}_h']:.1f} h" for k in ("deep", "core", "rem") if f"{k}_h" in r and pd.notna(r[f"{k}_h"]))
                g += (f'<rect x="{i * (cw + gap):.1f}" y="{Y(d):.1f}" width="{cw:.1f}" height="{rh:.2f}" fill="transparent"'
                      + tip(f"Night of {fmt_when(d, '%a %-d %b %Y')} | {M.clock(r.onset_h)} → {M.clock(r.wake_h)} | {r.asleep_h:.1f} h asleep{extra}", day=d + pd.Timedelta(days=1)) + "/>")
        if mode == "stages":
            leg = [(STAGE_COLORS[k], STAGE_NAMES[k]) for k in ("deep", "core", "rem", "awake")] + [("#5B6870", "No stages recorded")]
        elif mode == "weekday":
            leg = [("#FF7A45", "Friday and Saturday nights"), ("#5EA6E8", "Other nights")]
        elif mode == "place":
            regs = sorted({region(c) if isinstance(c, str) else "Unknown" for c in places.values}, key=list(NEON).index)
            leg = [(NEON[r], "Not recorded" if r == "Unknown" else r) for r in regs]
        else:
            leg = [(ramp(t, ["#FF7A45", "#F4C04E", "#C08BD6", "#5EA6E8", "#4FB39A"]), f"{lo + t * (hi - lo):.1f} h") for t in (0, 0.25, 0.5, 0.75, 1)]
        legend = (f'<div style="display:flex;flex-wrap:wrap;gap:6px 16px;font-size:10.5px;color:{NSUB}">' + "".join(
            f'<span style="display:inline-flex;align-items:center;gap:6px"><i style="width:16px;height:3px;background:{c};display:inline-block"></i>{esc(l)}</span>' for c, l in leg) + "</div>")
        body = legend + svg(736, top + CH + 14, g, "Every night as a line from sleep to waking, one column per year")
        foot = (f"{len(N):,} nights. Each column is a year, January at the top; each thin line is one night, from falling asleep to waking, in local time "
                "(7pm on the left to 1pm on the right). Dotted lines mark the typical bedtime and wake time that year. Gaps are nights the watch didn’t record. "
                + ("Stages are the watch’s estimate. " if mode == "stages" else ""))
        return [("a-thousand-nights", page(opts.kicker(f"{N.index.min():%b %Y} – {N.index.max():%b %Y}"), f"{len(N):,} nights" if len(N) != 1000 else "A thousand nights",
                                           "Every night I slept, one line each, from falling asleep to waking.", body, foot, dark=True, gap=12))]


# ---------------------------------------------------------------- week clock
@register
class WeekClock(Poster):
    id = "week_clock"
    title = "The week, hour by hour"
    description = "A clock of the whole week: when you move (or when your heart is busiest), hour by hour, Monday to Sunday."
    group = "Movement"

    @classmethod
    def _matrix(cls, data, what):
        if what == "heart":
            L = data.local_bins(data.hr_profile, 48)
            L = pd.DataFrame({h: L[[2 * h, 2 * h + 1]].mean(axis=1) for h in range(24)})
            # a UTC-day row shifted to local time mostly belongs to that local date
            return L, "bpm"
        L = data.local_bins(data.steps_hourly, 24)
        L = L[L.notna().any(axis=1)].fillna(0)
        return L, "steps"

    @classmethod
    def available(cls, data):
        ok = (not data.steps_hourly.empty and len(data.steps_hourly) >= 28) or (not data.hr_profile.empty and len(data.hr_profile) >= 28)
        return ok, "Needs hourly steps or heart rate (Apple Watch or iPhone) on at least 28 days."

    @classmethod
    def params(cls, data):
        o = []
        if not data.steps_hourly.empty:
            o.append(["steps", "Steps"])
        if not data.hr_profile.empty:
            o.append(["heart", "Heart rate"])
        return [{"key": "what", "label": "Measure", "type": "select", "default": o[0][0] if o else "steps", "options": o}]

    @classmethod
    def render(cls, data, opts):
        what = cls.p(data, opts, "what")
        L, unit = cls._matrix(data, what)
        A = L.groupby(L.index.weekday).mean().reindex(range(7))
        vals = A.to_numpy(dtype=float)
        lo, hi = np.nanmin(vals), np.nanmax(vals)
        cx, cy, R0, R1 = 368, 334, 72, 304
        rw = (R1 - R0) / 7
        stops = WARM if what == "steps" else ["#F1E9DA", "#E7C6D2", "#C77A9C", "#8A2F5C", "#3D1030"]
        g = ""
        pol = lambda r, a: (cx + r * math.sin(a), cy - r * math.cos(a))
        for wd in range(7):
            r0, r1 = R0 + wd * rw + 1, R0 + (wd + 1) * rw - 1
            for h in range(24):
                v = vals[wd, h]
                a0, a1 = h / 24 * 2 * math.pi + 0.006, (h + 1) / 24 * 2 * math.pi - 0.006
                p1, p2, p3, p4 = pol(r1, a0), pol(r1, a1), pol(r0, a1), pol(r0, a0)
                col = ramp((v - lo) / max(hi - lo, 1e-9), stops) if pd.notna(v) else BG
                g += (f'<path d="M{p1[0]:.1f} {p1[1]:.1f}A{r1:.1f} {r1:.1f} 0 0 1 {p2[0]:.1f} {p2[1]:.1f}L{p3[0]:.1f} {p3[1]:.1f}'
                      f'A{r0:.1f} {r0:.1f} 0 0 0 {p4[0]:.1f} {p4[1]:.1f}Z" fill="{col}"'
                      + tip(f"{DAYS[wd]}s, {_hour(h)}–{_hour(h + 1)} | {v:,.0f} {unit} on average" if pd.notna(v) else "") + "/>")
        for h in range(24):
            a = h / 24 * 2 * math.pi
            x, y = pol(R1 + 16, a)
            if h % 3 == 0:
                g += f'<text x="{x:.1f}" y="{y + 3.5:.1f}" text-anchor="middle" font-size="{11 if h % 6 == 0 else 9}" font-weight="{700 if h % 6 == 0 else 400}" fill="{INK if h % 6 == 0 else SUB}">{_hour(h)}</text>'
        for wd in range(7):
            x, y = pol(R0 + (wd + 0.5) * rw, -0.02)
            g += f'<text x="{x - 3:.1f}" y="{y + 3:.1f}" text-anchor="end" font-size="8.5" font-weight="600" fill="{INK}" stroke="{BG}" stroke-width="2.5" paint-order="stroke" pointer-events="none">{DAYS[wd][:3]}</text>'
        total = L.sum(axis=1).mean() if what == "steps" else np.nanmean(vals)
        g += (f'<text x="{cx}" y="{cy - 6}" text-anchor="middle" font-size="10" fill="{SUB}">{"a typical day" if what == "steps" else "average"}</text>'
              f'<text x="{cx}" y="{cy + 14}" text-anchor="middle" font-size="19" font-weight="700" fill="{INK}">{total:,.0f}</text>'
              f'<text x="{cx}" y="{cy + 27}" text-anchor="middle" font-size="9" fill="{SUB}">{unit}{"" if what == "steps" else ""}</text>')
        clock_svg = svg(736, 668, g, "Radial clock of the week, hour by hour")
        # weekday vs weekend profile
        wkd, wke = A.loc[0:4].mean(), A.loc[5:6].mean()
        PW, PH = 736, 104
        mx = np.nanmax([wkd.max(), wke.max()]) or 1
        mn = 0 if what == "steps" else np.nanmin([wkd.min(), wke.min()]) - 5
        PX = lambda h: 30 + h / 23 * (PW - 40)
        PY = lambda v: 8 + (1 - (v - mn) / max(mx - mn, 1e-9)) * (PH - 26)
        pg = ""
        for h in range(0, 24, 3):
            pg += f'<text x="{PX(h):.1f}" y="{PH - 4}" text-anchor="middle" font-size="8.5" fill="{SUB}">{_hour(h)}</text><line x1="{PX(h):.1f}" x2="{PX(h):.1f}" y1="6" y2="{PH - 16}" stroke="{LINE}" stroke-width="0.5"/>'
        for s, col, lab in ((wkd, "#3B73A8", "Weekdays"), (wke, "#D2572B", "Weekends")):
            pts = " L".join(f"{PX(h):.1f} {PY(v):.1f}" for h, v in s.items() if pd.notna(v))
            pg += f'<path d="M{pts}" fill="none" stroke="{col}" stroke-width="2.2" stroke-linejoin="round"/>'
        stats = []
        if what == "steps":
            day_hours = A.mean()
            stats.append(("Busiest hour", f"{_hour(day_hours.idxmax())}", f"{day_hours.max():,.0f} steps on average"))
            share = (L[list(range(0, 12))].sum(axis=1).sum() / max(L.sum(axis=1).sum(), 1))
            stats.append(("Before noon", f"{share:.0%}", "of the day’s steps"))
            first = lambda s: next((h for h in range(24) if s.loc[:h].sum() >= 0.1 * s.sum()), None)
            fd, fe = first(wkd), first(wke)
            if fd is not None and fe is not None:
                stats.append(("Weekend start", f"{fe - fd:+d} h", f"10% of steps by {_hour(fd)} on weekdays, {_hour(fe)} at weekends"))
            busiest = A.sum(axis=1)
            stats.append(("Busiest day", DAYS[int(busiest.idxmax())], f"{busiest.max():,.0f} steps on average"))
        else:
            hrs = A.mean()
            stats.append(("Calmest hour", _hour(hrs.idxmin()), f"{hrs.min():.0f} bpm"))
            stats.append(("Busiest hour", _hour(hrs.idxmax()), f"{hrs.max():.0f} bpm"))
        tiles = "".join(f'<div style="border-top:2px solid {INK};padding-top:5px"><div style="font-size:9.5px;color:{SUB};text-transform:uppercase;letter-spacing:.07em">{a}</div>'
                        f'<div style="font-size:22px;font-weight:700;letter-spacing:-.02em">{b}</div><div style="font-size:9.5px;color:{SUB}">{c}</div></div>' for a, b, c in stats)
        leg = (f'<div style="display:flex;gap:16px;font-size:10px;color:{SUB};align-items:center"><span>Fewer</span>'
               + "".join(f'<i style="width:22px;height:10px;background:{ramp(t, stops)};display:inline-block"></i>' for t in np.linspace(0, 1, 6))
               + f'<span>More {unit}</span><span style="margin-left:18px"><i style="display:inline-block;width:16px;height:2px;background:#3B73A8;vertical-align:middle"></i> Weekdays</span>'
               f'<span><i style="display:inline-block;width:16px;height:2px;background:#D2572B;vertical-align:middle"></i> Weekends</span></div>')
        body = leg + clock_svg + svg(PW, PH, pg, "Typical weekday and weekend by hour") + f'<div style="display:grid;grid-template-columns:repeat({len(stats)},1fr);gap:14px">{tiles}</div>'
        foot = (f"Average {unit} in each hour of each day of the week, over {len(L):,} days, in local time. Monday is the inner ring and Sunday the outer; midnight is at the top. "
                + ("Steps are the larger of Watch and iPhone in each hour. " if what == "steps" and data.source == "apple" else "")
                + "Time zones come from where each day was recorded; days with no known place use the device’s clock.")
        return [("week-clock", page(opts.kicker(f"{len(L):,} days · {'steps' if what == 'steps' else 'heart rate'} by the hour"), "The week, hour by hour",
                                    "When I move, around the clock, Monday to Sunday." if what == "steps" else "When my heart works hardest, around the week.", body, foot, gap=10))]


# ---------------------------------------------------------------- tree rings
@register
class TreeRings(Poster):
    id = "tree_rings"
    title = "Tree rings"
    description = "Each year a ring, each day a sliver, coloured by any measure you choose. The oldest year is at the centre."
    group = "Overview"

    @classmethod
    def available(cls, data):
        return (bool(data.available_metrics(60)), "Needs at least 60 days of a daily measure.")

    @classmethod
    def params(cls, data):
        ms = [m for m in data.available_metrics(60)]
        default = "steps" if "steps" in ms else (ms[0] if ms else "steps")
        return [{"key": "metric", "label": "Measure", "type": "select", "default": default, "options": [[m, METRICS[m][0]] for m in ms]}]

    @classmethod
    def render(cls, data, opts):
        key = cls.p(data, opts, "metric")
        s = data.daily_plus()[key].dropna()
        years = sorted(set(s.index.year))[-10:]
        s = s[s.index.year >= years[0]]
        lo, hi = s.quantile(0.03), s.quantile(0.97)
        cx, cy, R0, R1 = 368, 360, 46, 350
        rw = (R1 - R0) / len(years)
        pol = lambda r, a: (cx + r * math.sin(a), cy - r * math.cos(a))
        g = f'<circle cx="{cx}" cy="{cy}" r="{R1 + 2}" fill="#EFE8DA"/>'
        for i, y in enumerate(years):
            r0, r1 = R0 + i * rw + 0.6, R0 + (i + 1) * rw - 0.6
            ys = s[s.index.year == y]
            n = 366 if pd.Timestamp(y, 12, 31).dayofyear == 366 else 365
            for d, v in ys.items():
                a0, a1 = (d.dayofyear - 1) / n * 2 * math.pi, d.dayofyear / n * 2 * math.pi + 0.002
                p1, p2, p3, p4 = pol(r1, a0), pol(r1, a1), pol(r0, a1), pol(r0, a0)
                col = ramp((v - lo) / max(hi - lo, 1e-9), WARM)
                g += (f'<path d="M{p1[0]:.1f} {p1[1]:.1f}L{p2[0]:.1f} {p2[1]:.1f}L{p3[0]:.1f} {p3[1]:.1f}L{p4[0]:.1f} {p4[1]:.1f}Z" fill="{col}"'
                      + (tip(f"{fmt_when(d, '%a %-d %b %Y')} | {M.fmt(key, v, opts)}", day=d) if opts.interactive else "") + "/>")
        for m in range(12):
            a = (pd.Timestamp(2021, m + 1, 1).dayofyear - 1) / 365 * 2 * math.pi
            p1, p2 = pol(R0 - 4, a), pol(R1 + 6, a)
            lx, ly = pol(R1 + 18, a + 0.26)
            g += (f'<line x1="{p1[0]:.1f}" y1="{p1[1]:.1f}" x2="{p2[0]:.1f}" y2="{p2[1]:.1f}" stroke="{BG}" stroke-width="1.2"/>'
                  f'<text x="{lx:.1f}" y="{ly + 3.5:.1f}" text-anchor="middle" font-size="10" fill="{SUB}">{["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m]}</text>')
        for i, y in enumerate(years):
            r = R0 + (i + 0.5) * rw
            g += f'<text x="{cx + 3}" y="{cy - r + 3:.1f}" font-size="{min(9.5, rw * 0.6):.1f}" font-weight="700" fill="{INK}" stroke="#EFE8DA" stroke-width="2.6" paint-order="stroke" pointer-events="none">{y}</text>'
        agg = METRICS[key][4]
        g += f'<text x="{cx}" y="{cy + 4}" text-anchor="middle" font-size="9" font-weight="600" fill="{SUB}">{len(years)} yrs</text>'
        rings = svg(736, 730, g, f"Tree rings of {METRICS[key][0]}, one ring per year")
        leg = (f'<div style="display:flex;gap:10px;align-items:center;font-size:10px;color:{SUB}"><span>{M.fmt(key, lo, opts)} or less</span>'
               + "".join(f'<i style="width:24px;height:10px;background:{ramp(t, WARM)};display:inline-block"></i>' for t in np.linspace(0, 1, 7))
               + f'<span>{M.fmt(key, hi, opts)} or more</span></div>')
        per = s.groupby(s.index.year).agg(["median", "sum", "size"])
        cells = "".join(f'<div style="border-top:2px solid {ramp((r["median"] - lo) / max(hi - lo, 1e-9), WARM)};padding-top:4px"><b style="font-size:12px">{y}</b>'
                        f'<div style="font-size:10px;color:{SUB}">{"total " + M.fmt(key, r["sum"], opts) if agg == "sum" and key == "steps" else "typical " + M.fmt(key, r["median"], opts)}</div></div>' for y, r in per.iterrows())
        body = leg + rings + f'<div style="display:grid;grid-template-columns:repeat({min(len(per), 10)},1fr);gap:8px">{cells}</div>'
        foot = (f"{METRICS[key][0]}, {len(s):,} days. Each ring is a year, the oldest at the centre, read clockwise from January at the top; each sliver is a day, darker for higher values. "
                "Gaps are days with no data. The colour scale runs from the 3rd to the 97th percentile, so a few extreme days don’t wash out the rest.")
        return [(f"tree-rings-{key.replace('_', '-')}", page(opts.kicker(f"{years[0]} – {years[-1]} · {METRICS[key][0].lower()}"), "Tree rings",
                                                             f"Every day of {METRICS[key][0].lower()}, one ring per year.", body, foot, gap=10))]


# ---------------------------------------------------------------- inside the night
@register
class SleepStages(Poster):
    id = "sleep_stages"
    title = "Inside the night"
    description = "The tide of sleep stages through a typical night, and how the mix of deep, core and REM sleep changed month by month."
    group = "Sleep"

    @classmethod
    def available(cls, data):
        if data.nights.empty or "deep_h" not in data.nights:
            return False, "Needs sleep stages (Apple Watch with watchOS 9 or later, or Garmin)."
        return (data.nights.deep_h.notna().sum() >= 20, "Needs at least 20 nights with sleep stages.")

    @classmethod
    def render(cls, data, opts):
        N = data.nights[data.nights.deep_h.notna()]
        seg = data.sleep_segments
        seg = seg[seg.night.isin(N.index) & seg.stage.isin(["deep", "core", "rem", "awake"])] if not seg.empty else seg
        order = ["deep", "core", "rem", "awake"]
        body = ""
        TW, TH = 736, 300
        if len(seg):
            # share of nights in each stage, in 10-minute bins from 8pm to noon
            b0, nb = 20.0, 16 * 6
            counts = np.zeros((4, nb + 1))
            a = ((seg.t0 - seg.night).dt.total_seconds() / 3600).to_numpy()
            b = ((seg.t1 - seg.night).dt.total_seconds() / 3600).to_numpy()
            i0 = np.clip(np.floor((a - b0) * 6), 0, nb).astype(int)
            i1 = np.clip(np.ceil((b - b0) * 6), 0, nb).astype(int)
            k = seg.stage.map(order.index).to_numpy()
            ok = i1 > i0
            np.add.at(counts, (k[ok], i0[ok]), 1)
            np.add.at(counts, (k[ok], i1[ok]), -1)
            counts = np.cumsum(counts, axis=1)[:, :nb]
            nn = seg.night.nunique()
            share = np.minimum(counts / nn, 1)
            tot = share.sum(axis=0)
            X = lambda i: 20 + i / (nb - 1) * (TW - 40)
            mid = TH / 2 - 8
            sc = (TH - 50) / max(tot.max(), 1e-9)
            g = ""
            for hh in range(20, 37, 2):
                x = X((hh - b0) * 6)
                g += f'<line x1="{x:.1f}" x2="{x:.1f}" y1="6" y2="{TH - 26}" stroke="{NLINE}" stroke-width="0.6"/><text x="{x:.1f}" y="{TH - 10}" text-anchor="middle" font-size="9" fill="{NSUB}">{_hour(hh)}</text>'
            base = mid - tot * sc / 2
            for k, stg in enumerate(order):
                top_ = base.copy(); bot = base + share[k] * sc
                pts = " L".join(f"{X(i):.1f} {top_[i]:.1f}" for i in range(nb)) + " L" + " L".join(f"{X(i):.1f} {bot[i]:.1f}" for i in reversed(range(nb)))
                g += f'<path d="M{pts} Z" fill="{STAGE_COLORS[stg]}" fill-opacity="0.92"/>'
                base = bot
            if opts.interactive:
                for i in range(0, nb, 3):
                    h = b0 + i / 6
                    parts = " | ".join(f"{STAGE_NAMES[stg]}: {share[k, i]:.0%} of nights" for k, stg in enumerate(order))
                    g += f'<rect x="{X(i) - 3:.1f}" y="6" width="{3 * (TW - 40) / (nb - 1):.1f}" height="{TH - 32}" fill="transparent"' + tip(f"{M.clock(h)} | {parts}") + "/>"
            body += (f'<div style="font-size:11px;color:{NSUB}">The tide of a night: how many nights were in each stage at each time</div>'
                     + svg(TW, TH, g, "Share of nights in each sleep stage by time of night"))
        # month by month
        Mo = N[["deep_h", "core_h", "rem_h", "awake_h"]].resample("MS").mean()
        cnt = N.deep_h.resample("MS").size()
        Mo = Mo[cnt >= 5]
        if len(Mo):
            BW, BH = 736, 300 if len(seg) else 520
            n = len(Mo); bw = (BW - 40) / n
            mx = Mo.sum(axis=1).max()
            Yb = lambda v: BH - 26 - v / mx * (BH - 40)
            g = ""
            for hv in range(0, int(mx) + 1, 2):
                g += f'<line x1="34" x2="{BW}" y1="{Yb(hv):.1f}" y2="{Yb(hv):.1f}" stroke="{NLINE}" stroke-width="0.5"/><text x="28" y="{Yb(hv) + 3:.1f}" text-anchor="end" font-size="8.5" fill="{NSUB}">{hv}h</text>'
            for j, (d, r) in enumerate(Mo.iterrows()):
                x = 38 + j * bw; acc = 0.0
                for stg in order:
                    v = r[f"{stg}_h"]
                    if pd.isna(v):
                        continue
                    g += f'<rect x="{x:.1f}" y="{Yb(acc + v):.1f}" width="{max(bw - 1.2, 0.6):.1f}" height="{Yb(acc) - Yb(acc + v):.1f}" fill="{STAGE_COLORS[stg]}"/>'
                    acc += v
                g += (f'<rect x="{x:.1f}" y="{Yb(acc):.1f}" width="{bw:.1f}" height="{Yb(0) - Yb(acc):.1f}" fill="transparent"'
                      + tip(f"{d:%B %Y} ({cnt[d]} nights) | " + " | ".join(f"{STAGE_NAMES[s]}: {r[f'{s}_h']:.1f} h" for s in order if pd.notna(r[f'{s}_h'])),
                            filt=f"month={d:%Y-%m}") + "/>")
                if d.month == 1 or j == 0:
                    g += f'<text x="{x:.1f}" y="{BH - 10}" font-size="9" font-weight="700" fill="#EEF0EA">{d.year}</text>'
            body += (f'<div style="font-size:11px;color:{NSUB}">Month by month: the average night, layer by layer</div>'
                     + svg(BW, BH, g, "Average hours in each sleep stage per month"))
        tiles = []
        for stg in ("deep", "core", "rem"):
            v = N[f"{stg}_h"].median()
            tiles.append(f'<div style="border-top:3px solid {STAGE_COLORS[stg]};padding-top:5px"><div style="font-size:10px;color:{NSUB}">{STAGE_NAMES[stg]}, typical night</div>'
                         f'<div style="font-size:24px;font-weight:700">{v:.1f} h</div><div style="font-size:9.5px;color:{NSUB}">{v / N.asleep_h.median():.0%} of sleep</div></div>')
        aw = N.awake_h.median()
        tiles.append(f'<div style="border-top:3px solid {STAGE_COLORS["awake"]};padding-top:5px"><div style="font-size:10px;color:{NSUB}">Awake in the night</div>'
                     f'<div style="font-size:24px;font-weight:700">{aw * 60:.0f} min</div><div style="font-size:9.5px;color:{NSUB}">typical</div></div>')
        body = (f'<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:14px">{"".join(tiles)}</div>' + body)
        foot = (f"{len(N):,} nights with sleep stages, as the watch estimates them from movement and heart rate; they’re approximate, especially night to night. "
                "The tide shows, for each 10 minutes of the night, the share of nights spent in each stage (deep at the bottom), so its height is how many nights were asleep then. "
                "Months with fewer than 5 staged nights are left out.")
        return [("inside-the-night", page(opts.kicker(f"{len(N):,} nights with stages"), "Inside the night",
                                          "What my nights are made of: deep, core and REM sleep, from bedtime to morning.", body, foot, dark=True, gap=12))]
