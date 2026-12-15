"""The fitness line: every fitness signal in the export folded into one score over time."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .. import metrics as M
from .base import ACC, BG, INK, LINE, SUB, Poster, esc, page, register, svg, tip


@register
class FitnessLine(Poster):
    id = "fitness"
    title = "The fitness line"
    description = "One score for overall fitness over time, built from VO2 max, resting heart, HRV, movement, walking speed and sleep."
    group = "Fitness"

    @classmethod
    def available(cls, data):
        comps = M.fitness_components(data)
        if len(comps) < 2:
            return False, "Needs at least two of: VO2 max, resting heart rate, HRV, steps, exercise minutes, walking speed, sleep."
        F = M.fitness_score(data)
        need = 14 if M.full(data) is not data else 60
        return (F["score"].notna().sum() >= need if len(F) else False), f"Needs at least {need} days with a score."

    @classmethod
    def params(cls, data):
        out = [{"key": "window", "label": "Smoothing", "type": "select", "default": "28",
                "options": [["14", "2 weeks"], ["28", "4 weeks"], ["56", "8 weeks"], ["91", "3 months"]]},
               {"key": "braid", "label": "Show the parts", "type": "toggle", "default": True}]
        for k, lab, _, w, _ in M.fitness_components(data):
            out.append({"key": f"w_{k}", "label": f"Weight: {lab}", "type": "range", "min": 0, "max": 50, "step": 5, "default": w})
        return out

    @classmethod
    def render(cls, data, opts):
        comps = M.fitness_components(data)
        weights = {k: cls.p(data, opts, f"w_{k}") for k, *_ in comps}
        window = int(cls.p(data, opts, "window"))
        F = M.fitness_score(data, weights, window)
        S = F["score"]
        S = S.loc[S.first_valid_index():S.last_valid_index()]
        braid = cls.p(data, opts, "braid")
        live = [c for c in comps if weights[c[0]] > 0]
        tot_w = sum(weights[c[0]] for c in live) or 1

        # ---- headline numbers
        now_d = S.last_valid_index(); now = S[now_d]
        best_d = S.idxmax(); worst_d = S.idxmin()
        yr = S.get(now_d - pd.Timedelta(days=365))
        stats = [("Now", f"{now:.0f}", f"{now_d:%-d %b %Y}"), ("Best stretch", f"{S.max():.0f}", f"4 weeks to {best_d:%-d %b %Y}"),
                 ("Lowest", f"{S.min():.0f}", f"{worst_d:%-d %b %Y}")]
        if yr is not None and pd.notna(yr):
            stats.append(("A year earlier", f"{yr:.0f}", f"{'up' if now >= yr else 'down'} {abs(now - yr):.0f} since"))
        head = "".join(f'<div style="display:flex;flex-direction:column;gap:2px;border-top:2px solid {INK};padding-top:6px">'
                       f'<span style="font-size:10px;color:{SUB};text-transform:uppercase;letter-spacing:.08em">{a}</span>'
                       f'<span style="font-size:34px;font-weight:700;letter-spacing:-.03em;line-height:1">{b}</span>'
                       f'<span style="font-size:9.5px;color:{SUB}">{c}</span></div>' for a, b, c in stats)
        head = f'<div style="display:grid;grid-template-columns:repeat({len(stats)},1fr);gap:16px">{head}</div>'

        # ---- main line
        CW, CH, x0 = 736, 360 if braid else 640, 26
        t0, t1 = S.index.min(), S.index.max()
        span = max((t1 - t0).days, 1)
        X = lambda d: x0 + (d - t0).days / span * (CW - x0 - 6)
        Y = lambda v: 14 + (100 - v) / 100 * (CH - 40)
        g = ('<defs><linearGradient id="fitg" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="14" y2="' + f'{Y(0):.0f}' + '">'
             f'<stop offset="0" stop-color="{ACC}"/><stop offset="0.5" stop-color="#B0476B"/><stop offset="1" stop-color="#3B73A8"/></linearGradient>'
             '<linearGradient id="fita" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#D2572B" stop-opacity="0.28"/>'
             '<stop offset="1" stop-color="#3B73A8" stop-opacity="0.02"/></linearGradient></defs>')
        for v, lab in ((25, "25"), (50, "50 · your typical"), (75, "75"), (100, "100 · your best")):
            g += (f'<line x1="{x0}" x2="{CW}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="{LINE}" stroke-width="{1 if v == 50 else 0.6}" '
                  f'stroke-dasharray="{"none" if v == 50 else "2 4"}"/><text x="{x0 + 2}" y="{Y(v) - 4:.1f}" font-size="8.5" fill="{SUB}" stroke="{BG}" stroke-width="3" paint-order="stroke">{lab}</text>')
        for y in range(t0.year, t1.year + 1):
            d = pd.Timestamp(y, 1, 1)
            if t0 <= d <= t1:
                g += f'<line x1="{X(d):.1f}" x2="{X(d):.1f}" y1="14" y2="{Y(0):.1f}" stroke="{LINE}" stroke-width="0.6"/>'
            mid = max(d, t0) + (min(pd.Timestamp(y, 12, 31), t1) - max(d, t0)) / 2
            g += f'<text x="{X(mid):.1f}" y="{Y(0) + 16:.1f}" text-anchor="middle" font-size="11" font-weight="700" fill="{INK}">{y}</text>'
        segs, cur = [], []
        for d, v in S.items():
            if pd.isna(v):
                if cur:
                    segs.append(cur); cur = []
                continue
            cur.append((X(d), Y(v)))
        if cur:
            segs.append(cur)
        for sg in segs:
            line = "M" + " L".join(f"{a:.1f} {b:.1f}" for a, b in sg)
            g += f'<path d="{line} L{sg[-1][0]:.1f} {Y(0):.1f} L{sg[0][0]:.1f} {Y(0):.1f} Z" fill="url(#fita)"/>'
            g += f'<path d="{line}" fill="none" stroke="url(#fitg)" stroke-width="2.8" stroke-linejoin="round" stroke-linecap="round"/>'
        for d, v, lab, anchor in ((best_d, S.max(), f"best {S.max():.0f}", "middle"), (now_d, now, f"now {now:.0f}", "end")):
            g += (f'<circle cx="{X(d):.1f}" cy="{Y(v):.1f}" r="4.5" fill="{BG}" stroke="{INK}" stroke-width="2"/>'
                  f'<text x="{X(d):.1f}" y="{Y(v) - 10:.1f}" text-anchor="{anchor}" font-size="10" font-weight="700" fill="{INK}" stroke="{BG}" stroke-width="3" paint-order="stroke">{lab}</text>')
        for ds, label in opts.events:
            try:
                d = pd.Timestamp(ds.strip())
            except (ValueError, TypeError):
                continue
            if t0 <= d <= t1:
                g += (f'<line x1="{X(d):.1f}" x2="{X(d):.1f}" y1="20" y2="{Y(0):.1f}" stroke="{INK}" stroke-width="0.8" stroke-dasharray="3 3"/>'
                      f'<text x="{X(d) + 3:.1f}" y="26" font-size="8.5" fill="{INK}" stroke="{BG}" stroke-width="3" paint-order="stroke">{esc(label.strip())}</text>')
        if opts.interactive:
            wk = F.resample("W-MON", label="left", closed="left").mean()
            for d, r in wk.iterrows():
                if pd.isna(r.score) or d < t0 - pd.Timedelta(days=7):
                    continue
                parts = " | ".join(f"{lab}: {r[k]:.0f}" for k, lab, *_ in live if pd.notna(r.get(k)))
                g += (f'<rect x="{X(max(d, t0)):.1f}" y="14" width="{max(1.0, 7 / span * (CW - x0 - 6)):.2f}" height="{Y(0) - 14:.1f}" fill="transparent"'
                      + tip(f"Week of {d:%-d %b %Y} | Score {r.score:.0f} | {parts}", day=d + pd.Timedelta(days=3)) + "/>")
        main = svg(CW, CH, g, "Fitness score over time")

        # ---- the braid: one lane per component
        lanes = ""
        if braid:
            lh = min(46, 380 / max(len(comps), 1))
            yy = 0
            for k, lab, direction, _, _ in comps:
                col = M.FITNESS_COLORS.get(k, INK)
                s = F[k].loc[t0:t1]
                ly = lambda v: yy + 4 + (100 - v) / 100 * (lh - 12)
                d_ = ""
                pen = False
                for d, v in s.items():
                    if pd.isna(v):
                        pen = False; continue
                    d_ += ("L" if pen else "M") + f"{X(d):.1f} {ly(v):.1f}"
                    pen = True
                w = weights[k]
                raw = F[f"raw_{k}"].loc[t0:t1].dropna()
                now_raw = M.fmt(k, raw.iat[-1], opts) if len(raw) else "–"
                op = 1 if w > 0 else 0.35
                lanes += (f'<g opacity="{op}"><line x1="{x0}" x2="{CW}" y1="{ly(50):.1f}" y2="{ly(50):.1f}" stroke="{LINE}" stroke-width="0.6"/>'
                          f'<path d="{d_}" fill="none" stroke="{col}" stroke-width="1.5" stroke-linejoin="round"/>'
                          f'<text x="{x0 + 4}" y="{yy + 10:.1f}" font-size="9.5" font-weight="700" fill="{col}" stroke="{BG}" stroke-width="3" paint-order="stroke">{esc(lab)}'
                          f'<tspan font-weight="400" fill="{SUB}"> · {w / tot_w * 100 if w else 0:.0f}% of the score · latest {esc(now_raw if k != "sleep_h" else M.fmt("sleep_h", raw.iat[-1]) + " a night")}</tspan></text></g>')
                yy += lh
            lanes = (f'<div style="font-size:11px;color:{SUB}">What it’s made of: each part scored against my own history (0–100)</div>'
                     + svg(CW, yy, lanes, "Each component of the fitness score over time"))
        body = head + main + lanes
        used = ", ".join(f"{lab} ({weights[k] / tot_w * 100:.0f}%)" for k, lab, *_ in live)
        foot = (f"Each part is smoothed over the previous {window} days and then scored as a percentile of my own history: "
                "50 is a typical stretch for me, 100 my best, 0 my worst; lower resting heart rate scores higher, and sleep scores by closeness to 7.5 hours. "
                f"The line is the weighted average of the parts available that day: {used}. VO2 max is the watch’s estimate and is carried forward up to 60 days between readings. "
                "It compares me with myself, not with other people, and it isn’t a medical measure.")
        return [("fitness-line", page(opts.kicker(f"{t0:%b %Y} – {t1:%b %Y} · {len(live)} signals, one line"), "The fitness line",
                                      "Everything my watch knows about my fitness, folded into one line.", body, foot, gap=14))]
