"""Activity: every workout as a star, closing the rings, personal bests, and what moves together."""
from __future__ import annotations

from ..dates import when as fmt_when
import math

import numpy as np
import pandas as pd

from .. import metrics as M
from ..model import METRICS, WORKOUT_KINDS
from .base import (ACC, BG, COOL_WARM, INK, LINE, NIGHT, NLINE, NSUB, PANEL, SUB, Poster, esc, page, ramp, register, svg, tip)

# Warm, luminous, and as far apart in hue as the common kinds need (strength, walking, mind & body, cardio
# are pink, gold, lavender and sky): colour follows the kind, never its rank, so it's the same in every view.
KIND_COLORS = {"strength": "#FF6F9C", "walking": "#F7C548", "mind & body": "#B494F5", "cardio": "#5CC6F2",
               "running": "#FF8A4C", "hiking": "#7CD67E", "cycling": "#3FD1B8", "swimming": "#7FA8FF",
               "sports": "#C9E36B", "outdoor": "#E8A15B", "other": "#C9CFD2"}


def pack(items, xmin, xmax, max_dx=60.0, max_dy=12.0, step=0.7, give_up=False):
    """Place circles near where they belong without landing on top of each other.

    ``items`` is a list of (x, y, r) wanted positions, biggest first; r is the radius that must not
    be overlapped. Each circle takes the free spot closest to its own (moving sideways, in time,
    far more readily than up or down, in time of day). Returns the positions and how many found
    no free spot within reach (those keep their own position). With ``give_up``, stops at the
    first such circle (returning None, 1), for callers that will retry with smaller circles."""
    dxs = np.arange(-max_dx, max_dx + 1e-9, step)
    dys = np.arange(-max_dy, max_dy + 1e-9, 1.0)
    C = np.array([(dx, dy) for dx in dxs for dy in dys])
    C = C[np.argsort(C[:, 0] ** 2 + (3 * C[:, 1]) ** 2, kind="stable")]
    P = np.empty((0, 3))
    out, failed = [], 0
    for x, y, r in items:
        cand = C + (x, y)
        cand = cand[(cand[:, 0] - r >= xmin) & (cand[:, 0] + r <= xmax)]
        near = P[(np.abs(P[:, 0] - x) < max_dx + r + 15) & (np.abs(P[:, 1] - y) < max_dy + r + 15)] if len(P) else P
        found = None
        if not len(near):
            found = cand[0] if len(cand) else None
        else:
            lim = (r + near[:, 2] + 0.9) ** 2
            for a in range(0, len(cand), 256):          # nearest spots first, in small batches
                c = cand[a:a + 256]
                d2 = (c[:, None, 0] - near[None, :, 0]) ** 2 + (c[:, None, 1] - near[None, :, 1]) ** 2
                ok = np.flatnonzero((d2 >= lim[None, :]).all(axis=1))
                if len(ok):
                    found = c[ok[0]]
                    break
        if found is not None:
            px, py = found
        else:
            if give_up:
                return None, 1
            px, py = x, y
            failed += 1
        P = np.vstack([P, (px, py, r)])
        out.append((float(px), float(py)))
    return out, failed


def _dur(m: float) -> str:
    return M._dur(m) if pd.notna(m) else "–"


# ---------------------------------------------------------------- every workout
@register
class Workouts(Poster):
    id = "workouts"
    title = "Every workout"
    description = "Every workout as a star: when in the year and when in the day, sized by how long it lasted, coloured by kind."
    group = "Workouts"

    @classmethod
    def available(cls, data):
        return (not data.workouts.empty and len(data.workouts) >= 10), "Needs at least 10 workouts."

    @classmethod
    def params(cls, data):
        kinds = [k for k in WORKOUT_KINDS if not data.workouts.empty and (data.workouts.kind == k).any()]
        size = [["duration", "Duration"]]
        if not data.workouts.empty and data.workouts.kcal.notna().sum() > 5:
            size.append(["kcal", "Active energy"])
        if not data.workouts.empty and data.workouts.distance_km.notna().sum() > 5:
            size.append(["distance", "Distance"])
        return [{"key": "kind", "label": "Show", "type": "select", "default": "all", "options": [["all", "All kinds"]] + [[k, k.title()] for k in kinds]},
                {"key": "size", "label": "Size by", "type": "select", "default": "duration", "options": size}]

    @classmethod
    def render(cls, data, opts):
        W = data.workouts.copy()
        kind = cls.p(data, opts, "kind")
        if kind != "all":
            W = W[W.kind == kind]
        if W.empty:
            W = data.workouts.copy()
        size = cls.p(data, opts, "size")
        col = {"duration": "duration_min", "kcal": "kcal", "distance": "distance_km"}[size]
        W["start"] = pd.to_datetime(W.start)
        t0, t1 = W.start.min().normalize(), W.start.max().normalize() + pd.Timedelta(days=1)
        span = max((t1 - t0).days, 1)
        CW, CH, x0 = 736, 560, 44
        X = lambda t: x0 + (t - t0).total_seconds() / 86400 / span * (CW - x0 - 8)
        hours = W.start.dt.hour + W.start.dt.minute / 60
        h0 = max(0, math.floor(hours.quantile(0.01)) - 1); h1 = min(24, math.ceil(hours.quantile(0.99)) + 1)
        Y = lambda h: 14 + (h - h0) / max(h1 - h0, 1) * (CH - 40)
        vmax = W[col].quantile(0.98) if W[col].notna().any() else 1
        R = lambda v: 1.8 + math.sqrt(max(min(v, vmax), 0) / max(vmax, 1e-9)) * 9.5 if pd.notna(v) else 2.0
        g = ('<defs><filter id="wglow" x="-80%" y="-80%" width="260%" height="260%"><feGaussianBlur stdDeviation="2.4" result="b"/>'
             '<feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>')
        for h in range(int(h0), int(h1) + 1, 2):
            g += (f'<line x1="{x0}" x2="{CW}" y1="{Y(h):.1f}" y2="{Y(h):.1f}" stroke="{NLINE}" stroke-width="0.5"/>'
                  f'<text x="{x0 - 6}" y="{Y(h) + 3:.1f}" text-anchor="end" font-size="8.5" fill="{NSUB}">{M.clock(h).replace(":00", "")}</text>')
        for y in range(t0.year, t1.year + 1):
            d = pd.Timestamp(y, 1, 1)
            if t0 <= d <= t1:
                g += f'<line x1="{X(d):.1f}" x2="{X(d):.1f}" y1="10" y2="{CH - 22}" stroke="{NLINE}" stroke-width="0.8"/>'
            a, b = max(d, t0), min(pd.Timestamp(y + 1, 1, 1), t1)
            if (b - a).days > 20:
                g += f'<text x="{X(a + (b - a) / 2):.1f}" y="{CH - 6}" text-anchor="middle" font-size="11" font-weight="700" fill="#EEF0EA">{y}</text>'
        # Stars keep their place where there's room. Where many fall at once they're nudged in time so they
        # overlap only at the edges (up to about a third), never on top of each other; if a stretch is
        # busier still, every star shrinks a little, together, so sizes stay comparable.
        D = W.assign(h=W.start.dt.hour + W.start.dt.minute / 60, r=W[col].map(R)).sort_values("r", ascending=False)
        want = [(X(r.start), Y(r.h)) for r in D.itertuples()]
        scale, ov = 1.0, 0.08
        for ov in (0.08, 0.18, 0.28, 0.36):
            pos, failed = pack([(x, y, r * (1 - ov)) for (x, y), r in zip(want, D.r)], x0, CW, give_up=True)
            if not failed:
                break
        for sc in (0.92, 0.85, 0.78, 0.7, 0.62):
            if not failed:
                break
            scale = sc
            pos, failed = pack([(x, y, r * sc * (1 - ov)) for (x, y), r in zip(want, D.r)], x0, CW, give_up=sc > 0.62)
        D["px"], D["py"], D["r"] = [p[0] for p in pos], [p[1] for p in pos], D.r * scale
        # common kinds first, so a rare hike or match is drawn on top rather than buried
        rank = W.kind.value_counts()
        D = D.assign(n=D.kind.map(rank)).sort_values(["n", "r"], ascending=[False, False])
        stars = ""
        for r in D.itertuples():
            c = KIND_COLORS.get(r.kind, KIND_COLORS["other"])
            info = f"{r.type} · {fmt_when(r.start, '%a %-d %b %Y, %-I:%M%p')} | {_dur(r.duration_min)}"
            if pd.notna(r.distance_km):
                info += f" · {opts.dist(r.distance_km):.1f} {opts.dist_unit}"
            if pd.notna(r.kcal):
                info += f" | {r.kcal:,.0f} kcal"
            if pd.notna(r.avg_hr):
                info += f" · avg {r.avg_hr:.0f} bpm"
            stars += (f'<circle cx="{r.px:.1f}" cy="{r.py:.1f}" r="{r.r:.1f}" fill="{c}" fill-opacity="0.45" stroke="{c}" stroke-opacity="0.95" stroke-width="0.9"'
                      + tip(info, day=r.date) + "/>")
        g += f'<g filter="url(#wglow)">{stars}</g>'
        sky = svg(CW, CH, g, "Every workout plotted by date and time of day")
        # tally by kind
        T = W.groupby("kind").agg(n=("type", "size"), hours=("duration_min", lambda v: v.sum() / 60)).sort_values("hours", ascending=False)
        order = list(T.index)
        mx = T.hours.max() or 1
        rows = "".join(f'<div style="display:grid;grid-template-columns:96px 1fr 120px;gap:10px;align-items:center;font-size:10.5px"{tip(f"{k.title()}: {int(r.n)} workouts, {r.hours:,.0f} hours", filt=None, param=f"kind={k}")}>'
                       f'<span style="color:#EEF0EA;font-weight:600">{esc(k.title())}</span><span style="height:8px;border-radius:4px;background:{KIND_COLORS.get(k)};width:{max(r.hours / mx * 100, 1):.1f}%"></span>'
                       f'<span style="color:{NSUB};text-align:right">{int(r.n):,} · {r.hours:,.0f} h</span></div>' for k, r in T.head(8).iterrows())
        # weekly hours strip
        wk = W.set_index("start").groupby([pd.Grouper(freq="W-MON", label="left", closed="left"), "kind"]).duration_min.sum().unstack(fill_value=0) / 60
        wk = wk[[k for k in order if k in wk]]          # biggest kind at the bottom of every bar
        SW, SH = 736, 90
        g2 = ""
        if len(wk):
            mxw = wk.sum(axis=1).max() or 1
            for d, r in wk.iterrows():
                acc = 0.0; x = X(d)
                bw = max(7 / span * (CW - x0 - 8) - 0.6, 0.6)
                for k, v in r.items():
                    if v <= 0:
                        continue
                    hgt = v / mxw * (SH - 14)
                    g2 += f'<rect x="{x:.1f}" y="{SH - 2 - acc - hgt:.1f}" width="{bw:.2f}" height="{hgt:.1f}" fill="{KIND_COLORS.get(k)}"/>'
                    acc += hgt
                if opts.interactive and acc:
                    g2 += f'<rect x="{x:.1f}" y="0" width="{bw:.2f}" height="{SH}" fill="transparent"' + tip(f"Week of {fmt_when(d, '%-d %b %Y')} | {r.sum():.1f} hours") + "/>"
            g2 += f'<text x="0" y="10" font-size="8.5" fill="{NSUB}">hours a week (most: {mxw:.1f})</text>'
        body = (sky + svg(SW, SH, g2, "Hours of workouts per week")
                + f'<div style="display:flex;flex-direction:column;gap:5px">{rows}</div>')
        foot = (f"{len(W):,} workouts from {t0:%b %Y} to {(t1 - pd.Timedelta(days=1)):%b %Y}. Each star is one workout: across is the date, down is the time it started (local time where the export says), "
                f"and its size is the {'duration' if size == 'duration' else 'active energy' if size == 'kcal' else 'distance'}. "
                "Where many fall at once, stars are nudged a little in time so they overlap only at the edges, never on top of each other. "
                "Kinds group similar workout types (for example, all strength and core training). The strip shows hours per week.")
        what = "workouts" if kind == "all" else f"{kind} workouts"
        return [("every-workout", page(opts.kicker(f"{len(W):,} {what} · {W.duration_min.sum() / 60:,.0f} hours"), "Every workout",
                                       "Each star is a workout: when in the year, when in the day, and how big.", body, foot, dark=True, gap=12))]


# ---------------------------------------------------------------- rings
RING_COLS = {"move": "#D2572B", "exercise": "#2F6B5A", "stand": "#3B73A8"}


@register
class Rings(Poster):
    id = "rings"
    title = "Closing the rings"
    description = "Every day's move, exercise and stand goals as three small arcs, with how often each was met month by month."
    group = "Movement"

    @classmethod
    def available(cls, data):
        return (not data.rings.empty and len(data.rings) >= 30), "Needs Apple Watch activity rings on at least 30 days."

    @classmethod
    def params(cls, data):
        yrs = sorted(set(data.rings.index.year)) if not data.rings.empty else []
        return [{"key": "year", "label": "Year", "type": "select", "default": str(yrs[-1]) if yrs else "", "options": [[str(y), str(y)] for y in reversed(yrs)]}]

    @classmethod
    def render(cls, data, opts):
        R = data.rings
        year = int(cls.p(data, opts, "year") or R.index.year.max())
        if (R.index.year == year).sum() == 0:
            year = int(R.index.year.max())
        shown = [y for y in (year - 1, year) if (R.index.year == y).sum() >= 14]
        cell = 23.4
        g = ""
        oy = 0.0
        for yr in shown:
            Rk = R[R.index.year == yr]
            fk = pd.DataFrame({"move": Rk.move_kcal / Rk.move_goal.replace(0, np.nan), "exercise": Rk.exercise_min / Rk.exercise_goal.replace(0, np.nan),
                               "stand": Rk.stand_h / Rk.stand_goal.replace(0, np.nan)})
            g += f'<text x="0" y="{oy + 14:.1f}" font-size="15" font-weight="700" fill="{INK}">{yr}</text>'
            oy += 24
            for m in range(1, 13):
                y = oy + (m - 1) * cell
                g += f'<text x="0" y="{y + cell / 2 + 4:.1f}" font-size="9.5" fill="{SUB}">{pd.Timestamp(yr, m, 1):%b}</text>'
                for day in range(1, 32):
                    try:
                        d = pd.Timestamp(yr, m, day)
                    except ValueError:
                        continue
                    cx, cy = 34 + (day - 1) * cell + cell / 2, y + cell / 2
                    if d not in fk.index:
                        g += f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="1.2" fill="{LINE}"/>'
                        continue
                    f = fk.loc[d]
                    for k, rr in (("move", 10), ("exercise", 7), ("stand", 4)):
                        v = f[k]
                        g += f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{rr}" fill="none" stroke="{RING_COLS[k]}" stroke-opacity="0.13" stroke-width="2.4"/>'
                        if pd.notna(v) and v >= 0.995:
                            g += f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{rr}" fill="none" stroke="{RING_COLS[k]}" stroke-width="2.4"/>'
                        elif pd.notna(v) and v > 0.01:
                            a = v * 2 * math.pi
                            x2, y2 = cx + rr * math.sin(a), cy - rr * math.cos(a)
                            g += (f'<path d="M{cx:.1f} {cy - rr:.1f}A{rr} {rr} 0 {1 if v > 0.5 else 0} 1 {x2:.2f} {y2:.2f}" fill="none" stroke="{RING_COLS[k]}" '
                                  f'stroke-width="2.4" stroke-linecap="round"/>')
                    r = Rk.loc[d]
                    g += (f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{cell / 2:.1f}" fill="transparent"'
                          + tip(f"{fmt_when(d, '%a %-d %b %Y')} | Move {r.move_kcal:,.0f}/{r.move_goal:,.0f} kcal | Exercise {r.exercise_min:.0f}/{r.exercise_goal:.0f} min | Stand {r.stand_h:.0f}/{r.stand_goal:.0f} h", day=d) + "/>")
            oy += 12 * cell + 14
        grid = svg(736, oy, g, f"Activity rings for every day")
        Ry = R[R.index.year == year]
        frac = pd.DataFrame({"move": Ry.move_kcal / Ry.move_goal.replace(0, np.nan), "exercise": Ry.exercise_min / Ry.exercise_goal.replace(0, np.nan),
                             "stand": Ry.stand_h / Ry.stand_goal.replace(0, np.nan)})
        closed = (frac >= 1)
        mo = closed.groupby(closed.index.month).mean()
        bars = ""
        for k in ("move", "exercise", "stand"):
            cells = "".join(f'<div style="display:flex;flex-direction:column;align-items:center;gap:2px"><div style="width:100%;height:28px;background:{PANEL};position:relative;border-radius:3px;overflow:hidden">'
                            f'<div style="position:absolute;bottom:0;left:0;right:0;height:{mo.loc[m, k] * 100 if m in mo.index else 0:.0f}%;background:{RING_COLS[k]}"></div></div>'
                            f'<span style="font-size:8px;color:{SUB}">{"JFMAMJJASOND"[m - 1]}</span></div>' for m in range(1, 13))
            n, a, b = M._runs(closed[k])
            bars += (f'<div style="display:flex;flex-direction:column;gap:5px"><div><b style="color:{RING_COLS[k]};font-size:13px">{k.title()}</b>'
                     f'<span style="font-size:9.5px;color:{SUB}"> · closed {closed[k].mean():.0%} of days in {year} · best streak {n} days</span></div>'
                     f'<div style="display:grid;grid-template-columns:repeat(12,1fr);gap:3px">{cells}</div></div>')
        allc = closed.all(axis=1)
        body = grid + f'<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:18px">{bars}</div>'
        foot = (f"{len(Ry)} days with activity rings in {year}. Outer arc: move (active energy against your goal); middle: exercise minutes; inner: stand hours. "
                f"A full circle means the goal was met. All three closed on {int(allc.sum())} days. Bars show the share of days each goal was met per month.")
        return [(f"rings-{year}", page(opts.kicker(f"{year} · {int(allc.sum())} days with every ring closed"), "Closing the rings",
                                       f"Every day of {' and '.join(map(str, shown))}: move, exercise, stand.", body, foot, gap=12))]


# ---------------------------------------------------------------- personal bests
@register
class PersonalBests(Poster):
    id = "records"
    title = "Personal bests"
    description = "Records and streaks: biggest day, longest streak, calmest heart, longest night, highest point and more."
    group = "Overview"

    @classmethod
    def available(cls, data):
        from .base import Options
        return (len(M.records(data, Options())) >= 4, "Needs enough data for at least four records.")

    @classmethod
    def render(cls, data, opts):
        recs = M.records(data, opts)
        colors = {"Movement": "#D2572B", "Heart": "#B0476B", "Sleep": "#3B73A8", "Workouts": "#2F6B5A", "Places": "#8A5A97"}
        groups = []
        for grp in colors:
            items = [r for r in recs if r["group"] == grp]
            if not items:
                continue
            cards = "".join(f'<div style="background:#FFFFFF;border-radius:8px;padding:10px 12px;display:flex;flex-direction:column;gap:2px;border-left:4px solid {colors[grp]}"'
                            f'{tip(r["label"] + " | " + r["value"] + " | " + r["when"], day=r["day"]) if r["day"] else ""}>'
                            f'<span style="font-size:10px;color:{SUB}">{esc(r["label"])}</span><span style="font-size:24px;font-weight:700;letter-spacing:-.02em;line-height:1.1">{esc(r["value"])}</span>'
                            f'<span style="font-size:9.5px;color:{SUB}">{esc(r["when"])}{(" · " + esc(r["note"])) if r["note"] else ""}</span></div>' for r in items)
            groups.append(f'<div style="display:flex;flex-direction:column;gap:6px"><div style="font-size:13px;font-weight:700;color:{colors[grp]};text-transform:uppercase;letter-spacing:.1em">{grp}</div>'
                          f'<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px">{cards}</div></div>')
        body = f'<div style="display:flex;flex-direction:column;gap:16px">{"".join(groups)}</div>'
        D = data.daily_plus()
        foot = ("Records come straight from the export: single-day bests are the highest day recorded; heart records use 30-day medians so one odd reading can’t set them. "
                "Streaks count consecutive days that met the bar; a day with no data breaks a streak. Highest point and climbing come from GPS altitude, which can be off by a few hundred feet.")
        return [("personal-bests", page(opts.kicker(f"{D.index.min():%b %Y} – {D.index.max():%b %Y}" if len(D) else ""), "Personal bests",
                                        "The days, weeks and streaks that stand out.", body, foot, gap=14))]


# ---------------------------------------------------------------- what moves together
@register
class Relations(Poster):
    id = "relations"
    title = "What moves together"
    description = "Which of your measures rise and fall together, day to day, and a close look at any pair (with a lag, if you like)."
    group = "Explore"

    @classmethod
    def available(cls, data):
        return (len(data.available_metrics(30)) >= 3, "Needs at least three measures with 30 days each.")

    @classmethod
    def params(cls, data):
        ms = data.available_metrics(30)
        o = [[m, METRICS[m][0]] for m in ms]
        best = cls._best(data, "norm", 0)
        return [{"key": "x", "label": "Compare", "type": "select", "default": best[0], "options": o},
                {"key": "y", "label": "With", "type": "select", "default": best[1], "options": o},
                {"key": "lag", "label": "Second measure", "type": "select", "default": "0", "options": [["0", "Same day"], ["1", "Next day"], ["2", "Two days later"]]},
                {"key": "mode", "label": "Compare days with", "type": "select", "default": "norm",
                 "options": [["norm", "My recent normal (removes seasons and trends)"], ["raw", "Each other, as recorded"]]}]

    @classmethod
    def _best(cls, data, mode, lag):
        memo = data.__dict__.setdefault("_best_pair", {})
        if (mode, lag) not in memo:
            memo[(mode, lag)] = cls._find_best(data, mode, lag)
        return memo[(mode, lag)]

    @classmethod
    def _find_best(cls, data, mode, lag):
        ms = data.available_metrics(30)
        R = M.relations(data, mode, lag)
        R = R[~R.same] if len(R) else R
        if len(R):
            r = R.loc[R.r.abs().idxmax()]
            return r.x, r.y
        return (ms[0], ms[1]) if len(ms) > 1 else ("steps", "steps")

    @classmethod
    def render(cls, data, opts):
        mode = cls.p(data, opts, "mode"); lag = int(cls.p(data, opts, "lag"))
        x, y = cls.p(data, opts, "x"), cls.p(data, opts, "y")
        if x == y and lag == 0:
            x, y = cls._best(data, mode, lag)
        ms = [m for m in data.available_metrics(30) if not (m == "weight_kg" and data.daily_plus()[m].notna().sum() < 90)][:14]
        R = M.relations(data, mode, lag, metrics=ms)
        n = len(ms)
        cs = min(34, 400 / max(n, 1)); lw = 150
        g = ""
        lookup = {(r.x, r.y): r for r in R.itertuples()}
        for i, a in enumerate(ms):
            g += f'<text x="{lw - 6}" y="{20 + i * cs + cs / 2 + 3:.1f}" text-anchor="end" font-size="9.5" fill="{INK}">{esc(METRICS[a][0])}</text>'
            g += (f'<text transform="translate({lw + i * cs + cs / 2:.1f},{20 + n * cs + 6:.1f}) rotate(40)" font-size="9.5" fill="{INK}">{esc(METRICS[a][0])}</text>')
            for j, b in enumerate(ms):
                cx, cy = lw + j * cs + cs / 2, 20 + i * cs + cs / 2
                if lag == 0 and j >= i:
                    continue   # the same day both ways round: show each pair once
                g += f'<rect x="{cx - cs / 2:.1f}" y="{cy - cs / 2:.1f}" width="{cs:.1f}" height="{cs:.1f}" fill="none" stroke="{LINE}" stroke-width="0.5"/>'
                r = lookup.get((b, a))   # row = measure later, column = measure first
                if r is None:
                    continue
                col = ramp((r.r + 0.6) / 1.2, COOL_WARM)
                rad = max(1.2, math.sqrt(min(abs(r.r), 1)) * cs * 0.48)
                sel = (b == x and a == y)
                lab_txt = f"{METRICS[b][0]} → {METRICS[a][0]}{' (next day)' if lag == 1 else ' (two days later)' if lag == 2 else ''}"
                g += (f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{rad:.1f}" fill="{col}" fill-opacity="{0.35 if r.same else 0.95}"'
                      + (f' stroke="{INK}" stroke-width="2"' if sel else "")
                      + tip(f"{lab_txt} | r = {r.r:+.2f} over {r.n:,} days" + (" | the same activity measured two ways" if r.same else ""), param=f"x={b}&y={a}") + "/>")
        mat = svg(736, 20 + n * cs + 100, g, "Correlation matrix of daily measures")
        # featured pair
        P, B = M.pair(data, x, y, lag, mode)
        SW, SH, sx0 = 736, 250, 56
        g = ""
        txt = ""
        if len(P) >= 10:
            qx = P.x.quantile([0.01, 0.99]); qy = P.y.quantile([0.01, 0.99])
            X = lambda v: sx0 + (min(max(v, qx.iat[0]), qx.iat[1]) - qx.iat[0]) / max(qx.iat[1] - qx.iat[0], 1e-9) * (SW - sx0 - 10)
            Y = lambda v: 10 + (1 - (min(max(v, qy.iat[0]), qy.iat[1]) - qy.iat[0]) / max(qy.iat[1] - qy.iat[0], 1e-9)) * (SH - 44)
            for t in np.linspace(qx.iat[0], qx.iat[1], 5):
                g += f'<text x="{X(t):.1f}" y="{SH - 22}" text-anchor="middle" font-size="8.5" fill="{SUB}">{"+" if mode == "norm" and t > 0 else ""}{M.fmt(x, t, opts) if mode == "raw" else f"{t:.1f}"}</text>'
            for t in np.linspace(qy.iat[0], qy.iat[1], 5):
                g += (f'<line x1="{sx0}" x2="{SW}" y1="{Y(t):.1f}" y2="{Y(t):.1f}" stroke="{LINE}" stroke-width="0.5"/>'
                      f'<text x="{sx0 - 6}" y="{Y(t) + 3:.1f}" text-anchor="end" font-size="8.5" fill="{SUB}">{M.fmt(y, t, opts) if mode == "raw" else f"{t:+.1f}"}</text>')
            g += "".join(f'<circle cx="{X(a):.1f}" cy="{Y(b):.1f}" r="2.2" fill="{INK}" fill-opacity="{0.18 if len(P) > 400 else 0.35}"'
                         + (tip(f"{fmt_when(d, '%-d %b %Y')} | {METRICS[x][0]}: {a:.1f} | {METRICS[y][0]}: {b:.1f}", day=d) if opts.interactive else "") + "/>"
                         for d, a, b in zip(P.index, P.x, P.y))
            if len(B):
                band = " L".join(f"{X(r.x):.1f} {Y(r.hi):.1f}" for r in B.itertuples()) + " L" + " L".join(f"{X(r.x):.1f} {Y(r.lo):.1f}" for r in reversed(list(B.itertuples())))
                g += f'<path d="M{band} Z" fill="{ACC}" fill-opacity="0.15"/>'
                g += f'<path d="M{" L".join(f"{X(r.x):.1f} {Y(r.y):.1f}" for r in B.itertuples())}" fill="none" stroke="{ACC}" stroke-width="2.6" stroke-linejoin="round"/>'
            g += (f'<text x="{SW}" y="{SH - 6}" text-anchor="end" font-size="10" font-weight="600" fill="{INK}">{esc(METRICS[x][0])}{" vs my recent normal" if mode == "norm" else ""} →</text>'
                  f'<text x="{sx0}" y="8" font-size="10" font-weight="600" fill="{INK}">↑ {esc(METRICS[y][0])}{" (next day)" if lag == 1 else " (two days later)" if lag == 2 else ""}{" vs my recent normal" if mode == "norm" else ""}</text>')
            r = M.spearman(P.x, P.y)
            clock_y = METRICS[y][2] == "clock"
            direction = ("later" if r > 0 else "earlier") if clock_y else ("higher" if r > 0 else "lower")
            when = {0: "that day", 1: "the next day", 2: "two days later"}[lag]
            xl = METRICS[x][0].lower().replace("rem ", "REM ").replace("vo2", "VO2")
            yl = METRICS[y][0].lower().replace("rem ", "REM ").replace("vo2", "VO2")
            lead = f"On days with a later {xl}" if METRICS[x][2] == "clock" else f"On days with more {xl}"
            txt = (f'<div style="font-size:15px;line-height:1.35"><b>{esc(lead)}{" than usual" if mode == "norm" else ""}, {esc(yl)} {when} tended to be {direction}</b>'
                   f' <span style="color:{SUB}">({M.strength(r)}: r = {r:+.2f}, {len(P):,} days)</span></div>')
        scatter = svg(SW, SH, g, f"{METRICS[x][0]} against {METRICS[y][0]}")
        leg = (f'<div style="display:flex;gap:10px;align-items:center;font-size:10px;color:{SUB}"><span>Move in opposite directions</span>'
               + "".join(f'<i style="width:20px;height:10px;background:{ramp(t, COOL_WARM)};display:inline-block"></i>' for t in np.linspace(0, 1, 7))
               + '<span>Move together</span><span style="margin-left:12px">Bigger dot: stronger link · faded: the same activity measured two ways</span></div>')
        body = leg + mat + txt + scatter
        foot = (("Each day is compared with my own normal (the median of the previous 28 days), so seasons and long trends don’t create links on their own. " if mode == "norm"
                 else "Values are compared as recorded, so seasons and long-term trends can create links on their own. ")
                + "Dots in the grid show rank correlation (Spearman’s r) between the column measure and the row measure"
                + (" a day later" if lag == 1 else " two days later" if lag == 2 else "") + ". "
                "Below: every day as a dot, with the typical value (line) and middle half (band) across the range. These are patterns in my data, not causes: "
                "the same week of travel or illness can move many measures at once.")
        return [("what-moves-together", page(opts.kicker(f"{len(ms)} measures · {'vs my recent normal' if mode == 'norm' else 'as recorded'}"), "What moves together",
                                             "Which parts of my days rise and fall together.", body, foot, gap=10))]
