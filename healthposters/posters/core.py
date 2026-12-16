"""The six core posters of version 1."""
from __future__ import annotations

from ..dates import when as fmt_when
import math

import numpy as np
import pandas as pd

from ..geo import REGION_COLORS, country_name, region
from .base import (ACC, BG, INK, LINE, NIGHT, NSUB, PANEL, SUB, Options, Poster, esc, f0, legend, month_labels,
                   page, place_info, register, svg, tip, track_days)

STEP_SHADES = ["#EFE7D8", "#F3D2B5", "#EDB089", "#E2865A", "#C95A2E", "#7E2F12"]
STEP_BINS = [0, 2000, 5000, 8000, 12000, 20000, 1e12]


# ---------------------------------------------------------------- calendar
@register
class Calendar(Poster):
    id = "calendar"
    title = "Every day, one square"
    description = "A calendar of every day, shaded by steps, with GPS-activity days outlined."
    group = "Movement"

    @classmethod
    def available(cls, data):
        return (data.has("steps", 60), "Needs at least 60 days of step counts.")

    @classmethod
    def render(cls, data, opts):
        s = data.daily.steps.dropna()
        years = sorted(set(s.index.year))[-9:]
        s = s[s.index.year >= years[0]]
        outline = track_days(data)
        pitch = min(10.4, 690 / 54); cs = pitch * 0.86; x0 = 44
        blk = 7 * pitch + 15
        if len(years) * blk > 850:
            pitch = (850 / len(years) - 15) / 7; cs = pitch * 0.86; blk = 7 * pitch + 15
        g = ""
        for i, y in enumerate(years):
            oy = i * blk
            ys = s[s.index.year == y]
            g += f'<text x="0" y="{oy+12:.1f}" font-size="13" font-weight="700" fill="{INK}"{tip(f"{y}: {ys.sum():,.0f} steps", filt=f"year={y}")}>{y}</text>'
            g += f'<text x="0" y="{oy+26:.1f}" font-size="8.5" fill="{SUB}">{ys.sum()/1e6:.1f}M</text>'
            jan1 = pd.Timestamp(y, 1, 1); off = jan1.weekday()
            for d in pd.date_range(jan1, pd.Timestamp(y, 12, 31)):
                wk = (d.dayofyear - 1 + off) // 7
                xx, yy = x0 + wk * pitch, oy + d.weekday() * pitch
                v = s.get(d, np.nan)
                if pd.isna(v):
                    g += f'<rect x="{xx:.1f}" y="{yy:.1f}" width="{cs:.1f}" height="{cs:.1f}" rx="2" fill="none" stroke="{LINE}" stroke-width="0.6"/>'
                    continue
                k = int(np.searchsorted(STEP_BINS, v, side="right") - 1)
                st = f' stroke="{INK}" stroke-width="1.4"' if d in outline else ""
                g += f'<rect x="{xx:.1f}" y="{yy:.1f}" width="{cs:.1f}" height="{cs:.1f}" rx="2" fill="{STEP_SHADES[k]}"{st}{tip(f"{fmt_when(d, '%a %-d %b %Y')} | {v:,.0f} steps", day=d)}/>'
            if i == 0:
                for m, lab in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]):
                    d = pd.Timestamp(y, m + 1, 1); wk = (d.dayofyear - 1 + off) // 7
                    g += f'<text x="{x0+wk*pitch:.1f}" y="-6" font-size="9" fill="{SUB}">{lab}</text>'
        labs = ["under 2K", "2–5K", "5–8K", "8–12K", "12–20K", "20K+"]
        leg = "".join(f'<span style="display:inline-flex;align-items:center;gap:5px"><i style="width:11px;height:11px;border-radius:2px;background:{c};display:inline-block"></i>{l}</span>' for c, l in zip(STEP_SHADES, labs))
        if outline:
            leg += f'<span style="display:inline-flex;align-items:center;gap:5px"><i style="width:9px;height:9px;border-radius:2px;border:1.6px solid {INK};display:inline-block"></i>GPS activity</span>'
        body = (f'<div style="display:flex;flex-wrap:wrap;gap:6px 14px;font-size:10.5px;color:{SUB}">{leg}</div>'
                f'<div style="padding-top:14px">{svg(736, len(years)*blk, g, "Calendar heatmap of daily steps")}</div>')
        foot = (f'Every day from {s.index.min():%d %b %Y} to {s.index.max():%d %b %Y} ({len(s):,} days with steps), one square each, Monday at the top. '
                f'Shade is that day’s steps{" (higher of Watch and iPhone, since adding them double-counts)" if data.source == "apple" else ""}. '
                + (f'Outlined squares are the {len([d for d in outline if d in s.index])} days with a GPS-recorded activity. ' if outline else '')
                + 'Empty outlines are days with no step data.')
        return [("calendar", page(opts.kicker(f'{s.index.min():%b %Y} – {s.index.max():%b %Y} · {len(s):,} days'),
                                  "Every day, one square", "Years of walking as a calendar. Darker means more steps.", body, foot))]


# ---------------------------------------------------------------- wrapped
def _tile(label, value, note, bg, fg="#FFFFFF", delta=""):
    pill = ""
    if delta:
        shade = "rgba(255,255,255,0.18)" if fg == "#FFFFFF" else "rgba(31,42,38,0.07)"
        pill = (f'<span style="margin-left:auto;font-size:10.5px;font-weight:600;padding:2px 8px;border-radius:10px;'
                f'background:{shade};white-space:nowrap">{delta}</span>')
    return (f'<div style="background:{bg};color:{fg};border-radius:10px;padding:14px 16px;display:flex;flex-direction:column;gap:4px">'
            f'<span style="display:flex;align-items:center;gap:8px"><span style="font-size:11px;opacity:0.85">{label}</span>{pill}</span>'
            f'<span style="font-size:38px;font-weight:700;letter-spacing:-0.03em;line-height:1">{value}</span>'
            f'<span style="font-size:10px;opacity:0.85;line-height:1.3">{note}</span></div>')


def _year_stats(data, y, P, upto=None):
    """The headline numbers for one year, optionally only from 1 Jan up to ``upto`` (a day of the year),
    so a year still in progress can be compared with the same stretch of the year before."""
    keep = lambda idx: (idx.year == y) & ((idx.dayofyear <= upto) if upto else True)
    D = data.daily[keep(data.daily.index)]
    Py = P[keep(P.index)]
    st = D.steps.dropna() if "steps" in D else pd.Series(dtype=float)
    out = {"steps": st.sum() if len(st) else None, "steps_avg": st.mean() if len(st) else None,
           "best": st.max() if len(st) else None, "best_day": st.idxmax() if len(st) else None, "st": st, "Py": Py}
    tr = [t for t in data.tracks if t.date.year == y and (not upto or t.date.timetuple().tm_yday <= upto)]
    asc = np.nansum([t.ascent_m for t in tr]) if tr else np.nan
    out["climb"] = asc if np.isfinite(asc) and asc > 0 else None
    out["n_tracks"] = len(tr)
    tops = [(np.nanmax(t.ele), t) for t in tr if t.ele is not None and np.isfinite(t.ele).any()]
    out["top"] = max(tops, key=lambda x: x[0]) if tops else None
    ctry = Py.country.dropna() if "country" in Py else pd.Series(dtype=object)
    out["countries"] = ctry.nunique() if len(ctry) else None
    out["dist"] = D.distance_km.sum() if "distance_km" in D and D.distance_km.notna().sum() > 30 else None
    m = D.rhr.resample("MS").median().dropna() if "rhr" in D and D.rhr.notna().sum() > 30 else pd.Series(dtype=float)
    out["calm"] = (m.min(), m.idxmin()) if len(m) else None
    ny = data.nights[(data.nights.index.year == y) & ((data.nights.index.dayofyear <= upto) if upto else True)] if not data.nights.empty else []
    out["night"] = (ny.asleep_h.median(), len(ny)) if len(ny) >= 20 else None
    out["vo2"] = D.vo2.median() if "vo2" in D and D.vo2.notna().sum() >= 3 else None
    return out


def _vs(now, before, py, kind="pct", fmt="{:,.0f}", unit=""):
    """A short change label against the year before: "▲ 12% vs 2025", "▼ 3 bpm vs 2025", "same as 2025"."""
    if now is None or before is None or not np.isfinite(now) or not np.isfinite(before):
        return ""
    if kind == "pct":
        if before <= 0:
            return ""
        ch = (now - before) / before * 100
        if abs(ch) < 1:
            return f"same as {py}"
        return f'{"▲" if ch > 0 else "▼"} {abs(ch):.0f}% vs {py}'
    ch = now - before
    shown = fmt.format(abs(ch))
    if float(shown.replace(",", "")) == 0:
        return f"same as {py}"
    return f'{"▲" if ch > 0 else "▼"} {shown}{unit} vs {py}'


@register
class Wrapped(Poster):
    id = "wrapped"
    title = "Year wrapped"
    description = "One page per year: headline numbers against the year before, the year in steps and the countries visited."
    group = "Overview"
    ACCENTS = ["#D2572B", "#3B73A8", "#2F6B5A", "#8A5A97", "#B0476B"]

    @classmethod
    def years(cls, data):
        if "steps" not in data.daily:
            return []
        c = data.daily.steps.dropna().groupby(data.daily.steps.dropna().index.year).size()
        return [int(y) for y, n in c.items() if n >= 120]

    @classmethod
    def available(cls, data):
        return (bool(cls.years(data)), "Needs a year with at least 120 days of steps.")

    @classmethod
    def render(cls, data, opts):
        out = []
        P = place_info(data)
        for i, y in enumerate(cls.years(data)[-6:]):
            out.append((f"wrapped-{y}", cls._year(data, opts, y, P, cls.ACCENTS[i % len(cls.ACCENTS)])))
        return out

    @classmethod
    def _year(cls, data, opts, y, P, accent):
        steps_all = data.daily.steps.dropna()
        last = steps_all.index.max()
        # a year still in progress is compared with the same dates of the year before, not the whole of it
        upto = last.dayofyear if (last.year == y and last.dayofyear < pd.Timestamp(y, 12, 31).dayofyear - 7) else None
        S = _year_stats(data, y, P, upto)
        py = y - 1
        has_prev = (steps_all.index.year == py).sum() >= 60
        B = _year_stats(data, py, P, upto) if has_prev else {}
        pyl = str(py)
        vs = lambda key, **kw: _vs(S.get(key), B.get(key), pyl, **kw) if has_prev else ""
        st, Py = S["st"], S["Py"]
        tiles = []
        tiles.append(_tile("Steps", f"{S['steps']/1e6:.2f}M" if S["steps"] >= 1e6 else f0(S["steps"]),
                           f"{S['steps_avg']:,.0f} a day on average", accent, delta=vs("steps")))
        best = S["best_day"]
        where = Py.name.get(best, "")
        tiles.append(_tile("Biggest day", f0(S["best"]), f"steps · {best:%d %b}" + (f" · {esc(where)}" if where and where != "Not recorded" else ""),
                           INK, delta=vs("best")))
        if S["climb"] is not None:
            tiles.append(_tile("Climbed on GPS activities", f"{opts.height(S['climb']):,.0f} {opts.height_unit}",
                               f"{S['n_tracks']} activities · {S['climb']/8849:.1f}× Everest", "#2F6B5A", delta=vs("climb")))
        if S["top"] is not None:
            hv, ht = S["top"]
            bt = B.get("top")
            d = _vs(opts.height(hv), opts.height(bt[0]), pyl, kind="abs", unit=f" {opts.height_unit}") if has_prev and bt else ""
            tiles.append(_tile("Highest point", f"{opts.height(hv):,.0f} {opts.height_unit}", f"GPS altitude · {ht.date:%d %b}", "#3B73A8", delta=d))
        if S["countries"]:
            tiles.append(_tile("Countries", str(S["countries"]), "slept in or recorded in", PANEL, INK, delta=vs("countries", kind="abs")))
        if S["dist"] is not None:
            tiles.append(_tile(f"{'Miles' if opts.units == 'imperial' else 'Kilometres'} on foot", f0(opts.dist(S["dist"])),
                               "walking and running, all year" if not upto else f"walking and running, to {last.day} {last:%b}", PANEL, INK, delta=vs("dist")))
        if S["calm"] is not None:
            v, mo = S["calm"]
            d = _vs(v, B["calm"][0], pyl, kind="abs", fmt="{:.0f}", unit=" bpm") if has_prev and B.get("calm") else ""
            tiles.append(_tile("Calmest month", f"{v:.0f} bpm", f"resting heart rate · {mo:%B}", PANEL, INK, delta=d))
        if S["night"] is not None:
            v, n = S["night"]
            d = ""
            if has_prev and B.get("night"):
                mins = round((v - B["night"][0]) * 60)
                d = f"same as {pyl}" if abs(mins) < 5 else f'{"▲" if mins > 0 else "▼"} {abs(mins)} min vs {pyl}'
            tiles.append(_tile("Typical night", f"{v:.1f} h", f"asleep · {n} nights recorded", PANEL, INK, delta=d))
        if S["vo2"] is not None and len(tiles) < 8:
            d = _vs(S["vo2"], B.get("vo2"), pyl, kind="abs", fmt="{:.1f}") if has_prev else ""
            tiles.append(_tile("VO2 max", f"{S['vo2']:.1f}", "median estimate (mL/kg/min)", PANEL, INK, delta=d))
        ctry = Py.country.dropna()
        tiles = tiles[:8]
        grid = f'<div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px">{"".join(tiles)}</div>'
        cw = 736 / 366; paths = {}
        for d, v in st.items():
            xx = (d.dayofyear - 1) * cw + cw / 2; hgt = min(v, 40000) / 40000 * 150
            paths.setdefault(Py.color.get(d, REGION_COLORS["Unknown"]), []).append(f"M{xx:.2f} 160V{160-hgt:.1f}")
        strip = "".join(f'<path d="{"".join(v)}" stroke="{c}" stroke-width="{cw*0.8:.2f}"/>' for c, v in paths.items())
        for m, lab in enumerate("JFMAMJJASOND"):
            strip += f'<text x="{(pd.Timestamp(y, m+1, 1).dayofyear-1)*cw:.1f}" y="174" font-size="9" fill="{SUB}">{lab}</text>'
        body = grid + f'<div style="font-size:11px;color:{SUB};margin-top:2px">The year in steps, day by day</div>' + svg(736, 178, strip, f"Daily steps in {y}")
        if len(ctry):
            vc = Py.dropna(subset=["country"]).groupby(["country", "name", "color"]).size().sort_values(ascending=False)
            chips = "".join(f'<span style="display:inline-flex;align-items:center;gap:5px;padding:3px 8px;border-radius:12px;background:{PANEL};font-size:10px"><i style="width:7px;height:7px;border-radius:50%;background:{c};display:inline-block"></i>{esc(n)} <span style="color:{SUB}">{k}d</span></span>' for (cc, n, c), k in vc.items())
            body += f'<div style="display:flex;flex-wrap:wrap;gap:5px">{chips}</div>'
        foot = ("Steps per day as recorded" + (" (higher of Watch and iPhone)" if data.source == "apple" else "") + ". "
                "Climbing and highest point come from GPS-recorded activities only, and GPS altitude can be off by a few hundred feet. "
                + ("Countries come from " + ("the time zone saved with each night’s sleep" if data.source == "apple" else "where activities started") + ", filled between days that agree. " if len(ctry) else "")
                + "Bar colour shows region where known."
                + (f" Arrows compare each number with {py}" + (f" over the same dates (1 Jan to {last.day} {last:%b}), since {y} isn’t over yet" if upto else "")
                   + "; they show more or less, not better or worse." if has_prev else ""))
        tag = ("Your year in numbers." if not has_prev else f"Your year in numbers, against {py}"
               + (f" over the same dates (1 Jan – {last.day} {last:%b})." if upto else "."))
        return page(opts.kicker(f"{y} · wrapped"), str(y), tag, body, foot, gap=12, title_size=96)


# ---------------------------------------------------------------- resting HR
@register
class RestingHR(Poster):
    id = "resting_hr"
    title = "The resting heartbeat"
    description = "Resting heart rate drawn like a seismograph, one row per year."
    group = "Heart"

    @classmethod
    def available(cls, data):
        return (data.has("rhr", 60), "Needs at least 60 days of resting heart rate.")

    @classmethod
    def render(cls, data, opts):
        s = data.daily.rhr.dropna()
        years = sorted(set(s.index.year))[-7:]
        s = s[s.index.year >= years[0]]
        rowh = min(120, 770 / len(years)); x0 = 70; cw = (736 - x0) / 366
        lo, hi = max(35, s.quantile(0.005) - 5), min(120, s.quantile(0.995) + 5)
        Y = lambda v, i: i * rowh + 14 + (hi - min(max(v, lo), hi)) / (hi - lo) * (rowh - 34)
        med = s.rolling("30D", center=True).median()
        g = ""
        ticks = [v for v in range(40, 121, 10) if lo < v < hi]
        for i, y in enumerate(years):
            top = i * rowh + 14
            ys = s[s.index.year == y]
            g += f'<text x="0" y="{top+12:.1f}" font-size="13" font-weight="700" fill="{INK}"{tip(f"{y}: median {ys.median():.0f} bpm", filt=f"year={y}")}>{y}</text>'
            g += f'<text x="0" y="{top+28:.1f}" font-size="8.5" fill="{SUB}">median</text><text x="0" y="{top+42:.1f}" font-size="13" font-weight="700" fill="{ACC}">{ys.median():.0f}</text>'
            for v in ticks:
                g += f'<line x1="{x0}" x2="736" y1="{Y(v,i):.1f}" y2="{Y(v,i):.1f}" stroke="{LINE}" stroke-width="{0.9 if v % 20 == 0 else 0.4}"/>'
                if v % 20 == 0:
                    g += f'<text x="{x0-4}" y="{Y(v,i)+3:.1f}" text-anchor="end" font-size="7.5" fill="{SUB}">{v}</text>'
            p = "".join(f"M{x0+(d.dayofyear-1)*cw+cw/2:.1f} {Y(med[d], i):.1f}V{Y(v, i):.1f}" for d, v in ys.items())
            m = "M" + " L".join(f"{x0+(d.dayofyear-1)*cw+cw/2:.1f} {Y(med[d], i):.1f}" for d in ys.index)
            g += f'<path d="{p}" stroke="{INK}" stroke-opacity="0.55" stroke-width="0.9"/><path d="{m}" fill="none" stroke="{ACC}" stroke-width="1.8" stroke-linejoin="round"/>'
        g += month_labels(x0, cw, len(years) * rowh + 2)
        yrs = s.groupby(s.index.year).median()
        mm = s.resample("MS").median().dropna()
        body = (f'<div style="display:flex;gap:18px;font-size:10.5px;color:{SUB}"><span><i style="display:inline-block;width:18px;height:2px;background:{ACC};vertical-align:middle;margin-right:6px"></i>30-day median</span>'
                f'<span><i style="display:inline-block;width:1px;height:10px;background:{INK};vertical-align:middle;margin-right:6px"></i>Each day’s distance from it</span></div>'
                + svg(736, len(years) * rowh + 8, g, "Daily resting heart rate, one row per year"))
        foot = (f"Resting heart rate is the watch’s daily estimate ({len(s):,} days). Lower is generally fitter. Yearly medians: "
                + ", ".join(f"{y} {v:.0f}" for y, v in yrs.items()) + f" bpm. Calmest month {mm.idxmin():%b %Y} ({mm.min():.0f}). "
                "This shows change over time, not its cause: fitness, sleep, stress, altitude and illness all move it.")
        return [("resting-heartbeat", page(opts.kicker(f"{s.index.min():%b %Y} – {s.index.max():%b %Y} · {len(s):,} readings"),
                                           "The resting heartbeat", "My heart at rest, drawn like a seismograph.", body, foot))]


# ---------------------------------------------------------------- steps by country
def _pack(rs):
    P = []
    for r in rs:
        if not P:
            P.append([0.0, 0.0, r]); continue
        if len(P) == 1:
            P.append([P[0][2] + r + 0.8, 0.0, r]); continue
        best = None
        for i in range(len(P)):
            for j in range(i + 1, len(P)):
                x1, y1, r1 = P[i]; x2, y2, r2 = P[j]
                d = math.hypot(x2 - x1, y2 - y1); a = r1 + r + 0.8; b = r2 + r + 0.8
                if d == 0 or d > a + b or d < abs(a - b):
                    continue
                l = (a * a - b * b + d * d) / (2 * d); hh = math.sqrt(max(a * a - l * l, 0))
                for s in (1, -1):
                    x = x1 + l * (x2 - x1) / d - s * hh * (y2 - y1) / d
                    y = y1 + l * (y2 - y1) / d + s * hh * (x2 - x1) / d
                    if all(math.hypot(x - px, y - py) >= pr + r + 0.5 for px, py, pr in P):
                        sc = math.hypot(x * 0.85, y)
                        if best is None or sc < best[0]:
                            best = (sc, x, y)
        if best is None:  # fallback: place far right
            best = (0, max(p[0] + p[2] for p in P) + r + 1, 0)
        P.append([best[1], best[2], r])
    return P


@register
class StepsByCountry(Poster):
    id = "steps_by_country"
    title = "Steps by country"
    description = "Bubble chart: each bubble's area is the total steps taken in that country."
    group = "Places"

    @classmethod
    def available(cls, data):
        if not data.has("steps", 30):
            return False, "Needs step counts."
        c = data.country_by_day().dropna()
        return (c.nunique() >= 2, "Needs locations for at least two countries.")

    @classmethod
    def render(cls, data, opts):
        P = place_info(data)
        df = pd.DataFrame({"steps": data.daily.steps, "country": P.country}).dropna(subset=["steps"])
        df["country"] = df.country.fillna("??")
        g = df.groupby("country").steps.agg(["sum", "size"]).sort_values("sum", ascending=False)
        tot = df.steps.sum()
        bw, bh = 736, 560
        pk = _pack([math.sqrt(v) for v in g["sum"]])
        xs = [p[0] - p[2] for p in pk] + [p[0] + p[2] for p in pk]; ys = [p[1] - p[2] for p in pk] + [p[1] + p[2] for p in pk]
        s = min(bw / (max(xs) - min(xs)), bh / (max(ys) - min(ys))); cx0, cy0 = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        circ = labs = ""
        for cc, (x, y, r) in zip(g.index, pk):
            X, Y, R = bw / 2 + (x - cx0) * s, bh / 2 + (y - cy0) * s, r * s
            known = cc != "??"
            col = REGION_COLORS[region(cc)] if known else REGION_COLORS["Unknown"]
            name = country_name(cc) if known else "Not recorded"
            tc = "#FFFFFF" if known else INK
            row = g.loc[cc]
            circ += (f'<circle cx="{X:.1f}" cy="{Y:.1f}" r="{R:.1f}" fill="{col}"'
                     + tip(f"{name} | {row['sum']:,.0f} steps over {int(row['size'])} days | {row['sum'] / row['size']:,.0f} a day", filt=f"country={cc}") + "/>")
            if R >= 44:
                fs = min(30, R / 3.2, 1.7 * R / (len(name) * 0.6))
                labs += (f'<text x="{X:.1f}" y="{Y-fs*0.15:.1f}" text-anchor="middle" font-size="{fs:.1f}" font-weight="700" fill="{tc}">{esc(name)}</text>'
                         f'<text x="{X:.1f}" y="{Y+fs*0.95:.1f}" text-anchor="middle" font-size="{max(8,fs*0.5):.1f}" fill="{tc}">{row["sum"]/1e6:.2f}M · {int(row["size"])} days</text>')
            elif R >= 16 and len(name) * min(13, R / 2.6) * 0.6 <= 1.75 * R:
                fs = max(8.5, min(13, R / 2.6))
                labs += (f'<text x="{X:.1f}" y="{Y+fs*0.1:.1f}" text-anchor="middle" font-size="{fs:.1f}" font-weight="700" fill="{tc}">{esc(name)}</text>'
                         f'<text x="{X:.1f}" y="{Y+fs*1.15:.1f}" text-anchor="middle" font-size="{fs*0.78:.1f}" fill="{tc}">{row["sum"]/1e3:,.0f}K</text>')
            elif R >= 8 and known:
                labs += f'<text x="{X:.1f}" y="{Y+3:.1f}" text-anchor="middle" font-size="8" font-weight="700" fill="{tc}">{cc}</text>'
        rows = []
        for cc in g.index:
            r = g.loc[cc]; known = cc != "??"
            col = REGION_COLORS[region(cc)] if known else REGION_COLORS["Unknown"]
            rows.append(f'<div style="display:grid;grid-template-columns:10px 1fr 58px 34px 46px;gap:5px;align-items:center;padding:2px 0;border-bottom:1px solid {LINE}">'
                        f'<i style="width:8px;height:8px;border-radius:50%;background:{col};display:inline-block"></i><span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{esc(country_name(cc) if known else "Not recorded")}</span>'
                        f'<span style="text-align:right">{f0(r["sum"])}</span><span style="text-align:right;color:{SUB}">{int(r["size"])}</span><span style="text-align:right;color:{SUB}">{f0(r["sum"]/r["size"])}</span></div>')
        rows = rows[:45]
        k = math.ceil(len(rows) / 3)
        hdr = (f'<div style="display:grid;grid-template-columns:10px 1fr 58px 34px 46px;gap:5px;color:{SUB};font-size:8px;padding-bottom:2px;border-bottom:1px solid {INK}">'
               f'<span></span><span>Place</span><span style="text-align:right">Steps</span><span style="text-align:right">Days</span><span style="text-align:right">Avg/day</span></div>')
        cols = "".join(f'<div style="display:flex;flex-direction:column">{hdr}{"".join(rows[i*k:(i+1)*k])}</div>' for i in range(3))
        regs = sorted({region(c) if c != "??" else "Unknown" for c in g.index}, key=list(REGION_COLORS).index)
        body = (legend(regs) + svg(bw, bh, circ + f'<g pointer-events="none">{labs}</g>', "Bubble chart of total steps by country")
                + f'<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));column-gap:18px;font-size:8.5px;font-variant-numeric:tabular-nums;line-height:1.2">{cols}</div>')
        unk = g.loc["??"] if "??" in g.index else None
        how = "the time zone saved with each night’s sleep" if data.source == "apple" else "where recorded activities started"
        foot = (f"Each bubble’s area is proportional to the total steps taken in that country, so radius grows with the square root. "
                f"Country comes from {how}; a gap between two days in the same country is filled with that country. "
                + (f"“Not recorded” ({f0(unk['sum'])} steps, {int(unk['size'])} days) are days with no location. " if unk is not None else "")
                + (f"{int(data.places['how'].astype(str).str.contains('by you').sum())} days’ locations were set by hand (home country or date ranges). " if 'how' in data.places and data.places['how'].astype(str).str.contains('by you').any() else "")
                + "Bigger bubbles mostly mean more time spent there, not more walking per day.")
        n = g.index.drop("??", errors="ignore").nunique()
        return [("steps-by-country", page(opts.kicker(f"{df.index.min():%b %Y} – {df.index.max():%b %Y} · {n} countries"),
                                          f"{tot/1e6:.1f} million steps" if tot >= 1e6 else f"{f0(tot)} steps",
                                          "Where they were walked. Each bubble’s area is the total steps in that country.", body, foot, gap=12))]


# ---------------------------------------------------------------- chapters
@register
class Chapters(Poster):
    id = "chapters"
    title = "Chapters, side by side"
    description = "The same measures compared across periods of your life (default: your last three full years)."
    group = "Overview"
    METRICS = [("Steps a day", "steps", "{:,.0f}", None), ("Resting heart rate", "rhr", "{:.0f} bpm", "lower is generally better"),
               ("Heart rate variability", "hrv", "{:.0f} ms", "higher is generally better"), ("Sleep", "sleep_h", "{:.1f} h", None),
               ("Walking speed", "walk_speed_kmh", None, "higher is generally better"), ("VO2 max", "vo2", "{:.1f}", "higher is generally better"),
               ("Flights climbed a day", "flights", "{:.0f}", None), ("Distance on foot a day", "distance_km", None, None)]
    COLORS = ["#3B73A8", "#D2572B", "#2F6B5A", "#8A5A97"]

    @classmethod
    def periods(cls, data, opts):
        if opts.chapters:
            return [(n, pd.Timestamp(a), pd.Timestamp(b)) for n, a, b in opts.chapters][:4]
        if "steps" not in data.daily:
            return []
        c = data.daily.steps.dropna().groupby(data.daily.steps.dropna().index.year).size()
        yrs = [int(y) for y, n in c.items() if n >= 120][-3:]
        if len(yrs) >= 2:
            return [(str(y), pd.Timestamp(y, 1, 1), pd.Timestamp(y, 12, 31)) for y in yrs]
        idx = data.daily.steps.dropna().index
        if len(idx) >= 120:  # not enough full years: compare first and second half
            mid = idx[len(idx) // 2]
            return [("First half", idx.min(), mid - pd.Timedelta(days=1)), ("Second half", mid, idx.max())]
        return []

    @classmethod
    def available(cls, data):
        return (len(cls.periods(data, Options())) >= 2, "Needs at least two years (or chapters) with data.")

    @classmethod
    def render(cls, data, opts):
        per = cls.periods(data, opts)
        D = data.daily.copy()
        if not data.nights.empty:
            D["sleep_h"] = data.nights.asleep_h.reindex(D.index)
        rows = ""
        for lab, col, fmt, hint in cls.METRICS:
            if col == "walk_speed_kmh":
                fmt = "{:.2f} mph" if opts.units == "imperial" else "{:.1f} km/h"
            if col == "distance_km":
                fmt = "{:.1f} " + opts.dist_unit
            if col not in D:
                continue
            vals, ns = [], []
            for _, a, b in per:
                v = D.loc[a:b, col].median(); n = D.loc[a:b, col].notna().sum()
                if col in ("walk_speed_kmh", "distance_km") and pd.notna(v):
                    v = opts.dist(v)
                vals.append(v); ns.append(n)
            if sum(1 for v, n in zip(vals, ns) if pd.notna(v) and n >= 5) < 2:
                continue
            mx = max(v for v, n in zip(vals, ns) if pd.notna(v) and n >= 5)
            bars = ""
            for (name, a, b), v, n, c in zip(per, vals, ns, cls.COLORS):
                if pd.isna(v) or n < 5:
                    bars += f'<div style="height:20px;font-size:10px;color:{SUB};display:flex;align-items:center">not enough data</div>'
                    continue
                bars += (f'<div style="display:flex;align-items:center;gap:8px;height:20px"><div style="flex:1;position:relative;height:14px">'
                         f'<div style="position:absolute;left:0;top:0;bottom:0;width:{v/mx*100:.1f}%;background:{c};border-radius:3px"></div></div>'
                         f'<span style="width:84px;text-align:right;font-size:12px;font-weight:700;font-variant-numeric:tabular-nums">{fmt.format(v)}</span></div>')
            rows += (f'<div style="display:grid;grid-template-columns:170px 1fr;gap:16px;align-items:center;padding:9px 0;border-top:1px solid {LINE}">'
                     f'<div style="display:flex;flex-direction:column;gap:2px"><span style="font-size:14px;font-weight:700">{lab}</span><span style="font-size:9.5px;color:{SUB}">{hint or ""}</span></div>'
                     f'<div style="display:flex;flex-direction:column;gap:3px">{bars}</div></div>')
        heads = "".join(f'<div style="display:flex;flex-direction:column;gap:2px;border-top:4px solid {c};padding-top:8px"><span style="font-size:16px;font-weight:700">{esc(n)}</span>'
                        f'<span style="font-size:10px;color:{SUB}">{a:%b %Y} – {b:%b %Y}</span></div>' for (n, a, b), c in zip(per, cls.COLORS))
        body = f'<div style="display:grid;grid-template-columns:repeat({len(per)},minmax(0,1fr));gap:18px">{heads}</div><div style="display:flex;flex-direction:column">{rows}</div>'
        foot = ("Each bar is the median day in that period, so one unusual week doesn’t swing it; bars in a row are scaled to the largest. "
                "Rows with too little data are left out. These are differences between periods, not proof of what caused them: "
                "work, travel, season, age and routine usually change together.")
        title = "Chapters, side by side" if opts.chapters else ("Years, side by side" if per and per[0][0].isdigit() else "Then and now")
        return [("chapters", page(opts.kicker(f"{len(per)} periods · one body"), title,
                                  "The same measures, compared across periods of my life.", body, foot, gap=16))]


# ---------------------------------------------------------------- light paintings
@register
class LightPaintings(Poster):
    id = "light_paintings"
    title = "Light paintings"
    description = "Every GPS-recorded activity traced as a glowing line on black."
    group = "Workouts"
    MAX = 120

    @classmethod
    def pick(cls, data):
        tr = [t for t in data.tracks if t.distance_km >= 0.8]
        hikes = [t for t in tr if t.kind == "hiking"]
        chosen = hikes if len(hikes) >= 12 else tr
        if len(chosen) > cls.MAX:
            chosen = sorted(chosen, key=lambda t: -t.distance_km)[:cls.MAX]
        return sorted(chosen, key=lambda t: pd.Timestamp(t.start).tz_localize(None) if pd.Timestamp(t.start).tzinfo else pd.Timestamp(t.start)), (chosen is hikes or len(hikes) >= 12)

    @classmethod
    def available(cls, data):
        return (len(cls.pick(data)[0]) >= 4, "Needs at least 4 GPS-recorded activities.")

    @classmethod
    def render(cls, data, opts):
        tr, only_hikes = cls.pick(data)
        n = len(tr)
        cols = max(4, min(12, math.ceil(math.sqrt(n * 736 / 820))))
        rows = math.ceil(n / cols)
        TW = 736 / cols; TH = min(TW, 820 / rows - 13)
        neon = {"hiking": "#FF7A45", "walking": "#F4C04E", "running": "#5EA6E8", "cycling": "#4FB39A", "other": "#C08BD6"}
        out = ('<defs><filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="1.5" result="b"/>'
               '<feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>')
        for i, t in enumerate(tr):
            r, c = divmod(i, cols); ox, oy = c * TW, r * (TH + 13)
            step = max(1, len(t.lat) // 300)
            la, lo = t.lat[::step], t.lon[::step]
            k = math.cos(math.radians(float(np.mean(la)))); xx = lo * k
            span = max(np.ptp(xx), np.ptp(la), 1e-4); sc = (min(TW, TH) - 12) / span
            px = ox + TW / 2 + (xx - (xx.max() + xx.min()) / 2) * sc
            py = oy + TH / 2 - (la - (la.max() + la.min()) / 2) * sc
            d = "M" + " L".join(f"{a:.1f} {b:.1f}" for a, b in zip(px, py))
            out += (f'<path d="{d}" fill="none" stroke="{neon.get(t.kind, neon["other"])}" stroke-width="1.3" stroke-linejoin="round" stroke-linecap="round" filter="url(#glow)"'
                    + tip(f"{t.kind.title()} · {fmt_when(t.date, '%a %-d %b %Y')} | {opts.dist(t.distance_km):.1f} {opts.dist_unit}" + (f" · climbed {opts.height(t.ascent_m):,.0f} {opts.height_unit}" if np.isfinite(t.ascent_m) else ""), day=t.date) + "/>")
            if opts.interactive:
                out += f'<rect x="{ox:.1f}" y="{oy:.1f}" width="{TW:.1f}" height="{TH:.1f}" fill="transparent"' + tip(f"{t.kind.title()} · {fmt_when(t.date, '%a %-d %b %Y')} | {opts.dist(t.distance_km):.1f} {opts.dist_unit}", day=t.date) + "/>"
            out += f'<text x="{ox+TW/2:.1f}" y="{oy+TH+9:.1f}" text-anchor="middle" font-size="6.5" fill="{NSUB}">{t.date:%d %b %y} · {opts.dist(t.distance_km):.1f}{opts.dist_unit}</text>'
        kinds = sorted({t.kind for t in tr})
        leg = "".join(f'<span style="display:inline-flex;align-items:center;gap:6px"><i style="width:14px;height:3px;background:{neon.get(k, neon["other"])};display:inline-block"></i>{k.title()}</span>' for k in kinds)
        body = f'<div style="display:flex;gap:16px;font-size:10.5px;color:{NSUB}">{leg}</div>' + svg(736, rows * (TH + 13), out, "Grid of GPS routes drawn as glowing lines")
        what = "hikes" if only_hikes else "GPS-recorded activities"
        foot = (f"{n} {what}, oldest top-left, each traced from its own GPS track and scaled to fill its square, so a short loop and a long trek look the same size. "
                "No maps, no roads: only the path I took. Straight segments are gaps in GPS."
                + (f" Limited to the {cls.MAX} longest." if len(data.tracks) > cls.MAX and n == cls.MAX else ""))
        return [("light-paintings", page(opts.kicker(f"{n} {what} · drawn by satellite"), "Light paintings",
                                         "Every route, traced only by the GPS line I walked.", body, foot, dark=True, gap=12))]
