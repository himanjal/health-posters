"""Second wave of posters: heart-rate clock, a day in each country, sleep by country, travel arcs."""
from __future__ import annotations

from ..dates import when as fmt_when
import math
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ..geo import REGION_COLORS, _tables, country_name, region
from .base import (BG, INK, LINE, NIGHT, NLINE, NSUB, SUB, Options, Poster, esc, f0, legend, page, place_info, register, svg, tip)
from .core import Chapters
from ..geo import tzinfo_for

NEON = {"Americas": "#4FB39A", "Europe": "#FF7A45", "South Asia": "#F4C04E", "East & Southeast Asia": "#5EA6E8",
        "Middle East & Africa": "#C08BD6", "Oceania": "#E77BA0", "Unknown": "#5B6870"}
ZONE_LABELS = {"America/Los_Angeles": "US Pacific", "America/Denver": "US Mountain", "America/Phoenix": "US Arizona",
               "America/Chicago": "US Central", "America/New_York": "US Eastern", "America/Indiana/Indianapolis": "US Eastern",
               "America/Detroit": "US Eastern", "America/Anchorage": "Alaska", "Pacific/Honolulu": "Hawaii",
               "America/Vancouver": "Canada Pacific", "America/Toronto": "Canada Eastern", "Europe/Belgrade": "Serbia / Kosovo"}
ERA_COLORS = ["#5EA6E8", "#FF7A45", "#F4C04E", "#4FB39A"]


def _offset_hours(tz: str | None, day: pd.Timestamp) -> float | None:
    if not tz:
        return None
    try:
        return tzinfo_for(tz).utcoffset((day + pd.Timedelta(hours=12)).to_pydatetime()).total_seconds() / 3600
    except Exception:
        return None


# ---------------------------------------------------------------- heart-rate clock
@register
class HeartClock(Poster):
    id = "heart_clock"
    title = "The shape of my day"
    description = "A 24-hour clock of typical heart rate at each time of day, one loop per chapter or year."
    group = "Heart"

    @classmethod
    def available(cls, data):
        ok = not data.hr_profile.empty and len(data.hr_profile) >= 60
        return ok, "Needs intraday heart rate (Apple Watch) on at least 60 days."

    @classmethod
    def local_profiles(cls, data):
        P = data.hr_profile
        tz = data.country_by_day(P.index, col="tz") if "tz" in data.places else pd.Series(index=P.index, dtype=object)
        rows = {}
        for d, row in P.iterrows():
            off = _offset_hours(tz.get(d), d)
            if off is None:
                off = float(data.hr_offset.get(d, 0.0))
            shift = int(round(off * 2))            # half-hour bins
            vals = row.reindex(range(48)).to_numpy()
            rows[d] = np.roll(vals, shift)          # UTC bin -> local bin
        return pd.DataFrame.from_dict(rows, orient="index", columns=range(48))

    @classmethod
    def render(cls, data, opts):
        L = cls.local_profiles(data)
        per = [(n, a, b) for n, a, b in Chapters.periods(data, opts) if len(L.loc[a:b]) >= 20][:4]
        if not per:
            per = [("All days", L.index.min(), L.index.max())]
        allv = np.concatenate([L.loc[a:b].median().dropna().to_numpy() for _, a, b in per])
        lo, hi = math.floor(np.nanmin(allv) / 10) * 10 - 5, math.ceil(np.nanmax(allv) / 10) * 10 + 5
        R0, R1, cx, cy = 90, 300, 340, 330
        rad = lambda v: R0 + (min(max(v, lo), hi) - lo) / (hi - lo) * (R1 - R0)
        g = ""
        for v in range(int(math.ceil(lo / 20) * 20), int(hi) + 1, 20):
            g += f'<circle cx="{cx}" cy="{cy}" r="{rad(v):.1f}" fill="none" stroke="{NLINE}" stroke-width="0.8"/><text x="{cx+3}" y="{cy-rad(v)-3:.1f}" font-size="8.5" fill="{NSUB}">{v} bpm</text>'
        for hh in range(24):
            a = hh / 24 * 2 * math.pi - math.pi / 2
            g += f'<line x1="{cx+math.cos(a)*R0:.1f}" y1="{cy+math.sin(a)*R0:.1f}" x2="{cx+math.cos(a)*(R1+6):.1f}" y2="{cy+math.sin(a)*(R1+6):.1f}" stroke="{NLINE}" stroke-width="0.5"/>'
            if hh % 3 == 0:
                lab = {0: "midnight", 12: "noon"}.get(hh, f'{hh % 12 or 12}{"am" if hh < 12 else "pm"}')
                g += f'<text x="{cx+math.cos(a)*(R1+20):.1f}" y="{cy+math.sin(a)*(R1+20)+3:.1f}" text-anchor="middle" font-size="10" fill="#EEF0EA">{lab}</text>'
        stats = ""
        fmt = lambda b: f'{int(b // 2) % 12 or 12}:{"30" if b % 2 else "00"}{"am" if b < 24 else "pm"}'
        for (name, a, b), col in zip(per, ERA_COLORS):
            v = L.loc[a:b].median()
            v = pd.Series(np.r_[v.iloc[-1:], v, v.iloc[:1]]).rolling(3, center=True, min_periods=1).mean().iloc[1:-1]
            v.index = range(48)
            pts = [(cx + math.cos(k / 48 * 2 * math.pi - math.pi / 2) * rad(x), cy + math.sin(k / 48 * 2 * math.pi - math.pi / 2) * rad(x)) for k, x in v.dropna().items()]
            g += f'<path d="M{" L".join(f"{p:.1f} {q:.1f}" for p, q in pts)} Z" fill="{col}" fill-opacity="0.10" stroke="{col}" stroke-width="2.4" stroke-linejoin="round"/>'
            vv = v.dropna()
            stats += (f'<div style="display:flex;flex-direction:column;gap:3px;border-top:3px solid {col};padding-top:8px"><span style="font-size:13px;font-weight:700">{esc(name)}</span>'
                      f'<span style="font-size:10px;color:{NSUB}">Calmest {fmt(vv.idxmin())} · {vv.min():.0f} bpm</span><span style="font-size:10px;color:{NSUB}">Busiest {fmt(vv.idxmax())} · {vv.max():.0f} bpm</span></div>')
        g += f'<text x="{cx}" y="{cy-6}" text-anchor="middle" font-size="12" fill="{NSUB}">a day in</text><text x="{cx}" y="{cy+14}" text-anchor="middle" font-size="18" font-weight="700" fill="#EEF0EA">heartbeats</text>'
        body = (f'<div style="display:flex;justify-content:center">{svg(680, 660, g, "Radial clock of typical heart rate by time of day")}</div>'
                f'<div style="display:grid;grid-template-columns:repeat({len(per)},minmax(0,1fr));gap:20px">{stats}</div>')
        tzsrc = "the time zone saved with each night’s sleep" if "tz" in data.places and data.places["tz"].notna().any() else "the time zone the device recorded"
        foot = (f"Median, across days, of each half-hour’s average heart rate in local time ({len(L):,} days), using {tzsrc}. Further from the centre means a faster heart. "
                "The watch measures far more often during workouts, so active hours weigh heavily; read the shapes as daily rhythm, not resting fitness. "
                "Chapters come from your settings (default: your last three years).")
        return [("shape-of-my-day", page(opts.kicker(f"{L.index.min():%Y} – {L.index.max():%Y} · {len(L):,} days of heart rate"),
                                         "The shape of my day", "When my heart ran fast and slow, around the clock.", body, foot, dark=True, gap=12))]


# ---------------------------------------------------------------- a day in each country
@register
class DayByCountry(Poster):
    id = "day_by_country"
    title = "A day in each country"
    description = "Every day as a dot, grouped by country and sorted by the typical day."
    group = "Places"
    MAXROWS = 36

    @classmethod
    def available(cls, data):
        if not data.has("steps", 30):
            return False, "Needs step counts."
        return (data.country_by_day().dropna().nunique() >= 2, "Needs locations for at least two countries.")

    @classmethod
    def render(cls, data, opts):
        P = place_info(data)
        df = pd.DataFrame({"steps": data.daily.steps, "country": P.country.fillna("??")}).dropna(subset=["steps"])
        gg = df.groupby("country").steps.agg(["median", "size"])
        dropped = 0
        if len(gg) > cls.MAXROWS:
            keep = gg.sort_values("size", ascending=False).index[:cls.MAXROWS]
            dropped = len(gg) - cls.MAXROWS
            gg = gg.loc[keep]
        gg = gg.sort_values("median", ascending=False)
        n = len(gg); rh = min(24, 752 / n); xL, xR = 150, 696
        xmax = float(max(20000, math.ceil(df.steps.quantile(0.999) / 10000) * 10000))
        X = lambda v: xL + min(v, xmax) / xmax * (xR - xL)
        rng = np.random.default_rng(3)
        ax = "".join(f'<line x1="{X(t):.1f}" x2="{X(t):.1f}" y1="12" y2="{n*rh+18:.1f}" stroke="{LINE}" stroke-dasharray="2 3"/><text x="{X(t):.1f}" y="8" text-anchor="middle" font-size="9" fill="{SUB}">{t//1000:.0f}K</text>' for t in range(0, int(xmax) + 1, 10000))
        body = ""
        for i, (cc, r) in enumerate(gg.iterrows()):
            y = i * rh + rh / 2 + 16; v = df[df.country == cc].steps.to_numpy()
            col = REGION_COLORS[region(cc)] if cc != "??" else REGION_COLORS["Unknown"]
            jit = rng.uniform(-rh * 0.32, rh * 0.32, len(v))
            op = 0.35 if len(v) > 200 else (0.6 if len(v) > 30 else 0.85)
            body += f'<line x1="{xL}" x2="{xR}" y1="{y:.1f}" y2="{y:.1f}" stroke="{LINE}" stroke-width="0.6"/>'
            body += f'<path d="{"".join(f"M{X(a):.1f} {y+j:.1f}h0" for a, j in zip(v, jit))}" stroke="{col}" stroke-opacity="{op}" stroke-width="4.2" stroke-linecap="round" fill="none"/>'
            body += f'<line x1="{X(r["median"]):.1f}" x2="{X(r["median"]):.1f}" y1="{y-rh*0.42:.1f}" y2="{y+rh*0.42:.1f}" stroke="{INK}" stroke-width="2"/>'
            name = country_name(cc) if cc != "??" else "Not recorded"
            body += f'<rect x="0" y="{y - rh / 2:.1f}" width="{xR:.0f}" height="{rh:.1f}" fill="transparent"' + tip(f"{name} | {int(r['size'])} days · typical {r['median']:,.0f} steps", filt=f"country={cc}") + "/>"
            body += f'<text x="0" y="{y+3.5:.1f}" font-size="10.5" font-weight="600" fill="{INK}">{esc(name)}</text><text x="{xL-8}" y="{y+3.5:.1f}" font-size="9" text-anchor="end" fill="{SUB}">{f0(r["median"])}</text>'
        sv = svg(736, n * rh + 24, ax + body, "Daily steps for every day, grouped by country")
        content = f'<div style="display:flex;gap:16px;font-size:10px;color:{SUB}"><span style="width:{xL-8}px;text-align:right">Median steps/day</span><span>Steps that day →</span></div>' + sv
        foot = (f"Sorted by the median day. Countries with only a few days rank on very little, so read their position lightly. "
                + (f"{dropped} countries with the fewest days are left out to fit. " if dropped else "")
                + f"Days above {xmax:,.0f} steps sit at the right edge. Where you walked most reflects what you were doing there, not the country itself.")
        return [("day-by-country", page(opts.kicker(f"{len(df):,} days · {n} places"), "A day in each country",
                                        "Every dot is one day. The black tick is the typical (median) day.", content, foot))]


# ---------------------------------------------------------------- sleep by country
@register
class SleepByCountry(Poster):
    id = "sleep_by_country"
    title = "How I slept, where"
    description = "Typical bedtime to waking in each country, with how often you were asleep at each hour."
    group = "Sleep"

    @classmethod
    def available(cls, data):
        if data.nights.empty or len(data.nights) < 20:
            return False, "Needs at least 20 nights of sleep."
        c = data.country_by_day(data.nights.index).dropna()
        return (c.value_counts().ge(4).sum() >= 2, "Needs sleep recorded in at least two countries (4+ nights each).")

    @classmethod
    def render(cls, data, opts):
        N = data.nights.copy()
        N["country"] = data.country_by_day(N.index).values
        N = N.dropna(subset=["country"])
        g = N.groupby("country").agg(n=("asleep_h", "size"), on=("onset_h", "median"), wk=("wake_h", "median"), sl=("asleep_h", "median")).query("n>=4").sort_values("on")
        g = g.head(18)
        c0, c1 = 20, 37; xL, xR = 150, 690
        X = lambda h: xL + (min(max(h, c0), c1) - c0) / (c1 - c0) * (xR - xL)
        rh = min(52, 760 / len(g)); out = ""
        for hh, lab in ((22, "10pm"), (24, "midnight"), (26, "2am"), (28, "4am"), (30, "6am"), (32, "8am"), (34, "10am"), (36, "noon")):
            out += f'<line x1="{X(hh):.1f}" x2="{X(hh):.1f}" y1="14" y2="{len(g)*rh+18:.1f}" stroke="{LINE}" stroke-dasharray="2 3"/><text x="{X(hh):.1f}" y="8" text-anchor="middle" font-size="9" fill="{SUB}">{lab}</text>'
        for i, (cc, r) in enumerate(g.iterrows()):
            y = i * rh + rh / 2 + 18; col = REGION_COLORS[region(cc)]
            nn = N[N.country == cc]
            for t in np.arange(c0, c1, 0.25):
                fr = float(((nn.onset_h <= t) & (nn.wake_h > t)).mean())
                if fr > 0.01:
                    out += f'<rect x="{X(t):.1f}" y="{y-rh*0.3:.1f}" width="{X(t+0.25)-X(t)+0.3:.1f}" height="{rh*0.6:.1f}" fill="{col}" fill-opacity="{fr*0.85:.2f}"/>'
            out += f'<line x1="{X(r.on):.1f}" x2="{X(r.wk):.1f}" y1="{y:.1f}" y2="{y:.1f}" stroke="{col}" stroke-width="5" stroke-linecap="round"/>'
            from ..metrics import clock as _clk
            out += (f'<rect x="0" y="{y - rh / 2:.1f}" width="{xR:.0f}" height="{rh:.1f}" fill="transparent"'
                    + tip(f"{country_name(cc)} · {int(r.n)} nights | typically {_clk(r.on)} → {_clk(r.wk)} | {r.sl:.1f} h asleep", filt=f"country={cc}") + "/>")
            out += f'<text x="0" y="{y+1:.1f}" font-size="11" font-weight="600" fill="{INK}">{esc(country_name(cc))}</text><text x="0" y="{y+12:.1f}" font-size="8.5" fill="{SUB}">{int(r.n)} nights</text>'
            out += f'<text x="{xL-8}" y="{y+4:.1f}" text-anchor="end" font-size="11" font-weight="700" fill="{INK}">{r.sl:.1f}h</text>'
        body = (f'<div style="display:flex;gap:18px;font-size:10px;color:{SUB}"><span style="width:142px;text-align:right">Typical hours asleep</span><span>Shading: share of nights asleep at that hour · line: typical bedtime to wake</span></div>'
                + svg(736, len(g) * rh + 24, out, "Typical bedtime to wake time in each country"))
        small = N.country.value_counts(); small = small[small < 4]
        foot = (f"Countries with at least 4 recorded nights, sorted by bedtime, in local time. "
                + (f"{int(small.sum())} nights in {len(small)} other places are left out as too few. " if len(small) else "")
                + "Only nights the watch recorded count, so places where it was often charging overnight are underrepresented. Differences reflect what you were doing there, not the country.")
        return [("sleep-by-country", page(opts.kicker(f"{len(N):,} nights · by country"), "How I slept, where",
                                          "My typical night in each country, from bedtime to waking.", body, foot))]


# ---------------------------------------------------------------- travel arcs
@register
class TravelArcs(Poster):
    id = "travel_arcs"
    title = "The journey, one arc at a time"
    description = "Every move between places drawn as arcs, with every stay listed in order."
    group = "Places"

    @classmethod
    def nodes(cls, data):
        """Per-day node key and coordinates: time zone where known (Apple), else country."""
        coords = _tables()[2]
        by_tz = {tz: (la, lo, cc) for cc, tz, la, lo in coords}
        by_cc = {}
        for cc, tz, la, lo in coords:
            by_cc.setdefault(cc, (la, lo, cc))
        pl = data.places.sort_index()
        if "how" in pl:  # a home-country fill isn't a journey; hand-added trips are
            pl = pl[~pl["how"].astype(str).str.startswith("home")]
        keys, info = [], {}
        for d, r in pl.iterrows():
            tz, cc = r.get("tz"), r.get("country")
            if isinstance(tz, str) and tz in by_tz:
                k = tz; la, lo, _ = by_tz[tz]
                label = ZONE_LABELS.get(tz) or (country_name(cc) if sum(1 for c in coords if c[0] == cc) == 1
                                                else f'{country_name(cc)} · {tz.split("/")[-1].replace("_", " ")}')
            elif isinstance(cc, str) and cc in by_cc:
                k = cc; la, lo, _ = by_cc[cc]; label = country_name(cc)
            else:
                continue
            keys.append((d, k)); info[k] = (la, lo, cc, label)
        return keys, info

    @classmethod
    def available(cls, data):
        if data.places.empty:
            return False, "Needs locations (Apple sleep time zones, Garmin activity locations, or a home country plus trips)."
        keys, info = cls.nodes(data)
        return (len(info) >= 3, "Needs at least three different places.")

    @classmethod
    def render(cls, data, opts):
        keys, info = cls.nodes(data)
        days = pd.Series([k for _, k in keys]).value_counts()
        moves, runs, prev = {}, [], None
        for d, k in keys:
            if k != prev:
                if prev is not None:
                    moves[(prev, k)] = moves.get((prev, k), 0) + 1
                runs.append([d, d, k]); prev = k
            else:
                runs[-1][1] = d
        lats = [v[0] for v in info.values()]; lons = [v[1] for v in info.values()]
        lat0, lat1 = min(lats) - 8, max(lats) + 10; lon0, lon1 = min(lons) - 12, max(lons) + 18
        MW = 736; MH = max(260, min(470, MW * (lat1 - lat0) / (lon1 - lon0) * 1.1))
        X = lambda lo: (lo - lon0) / (lon1 - lon0) * MW
        Y = lambda la: (lat1 - la) / (lat1 - lat0) * MH
        g = ""
        for lo in range(int(lon0 // 30 * 30), int(lon1) + 1, 30):
            if lon0 <= lo <= lon1:
                g += f'<line x1="{X(lo):.1f}" x2="{X(lo):.1f}" y1="0" y2="{MH:.1f}" stroke="{NLINE}" stroke-width="0.6" stroke-dasharray="1 4"/>'
        for la in range(int(lat0 // 15 * 15), int(lat1) + 1, 15):
            if lat0 <= la <= lat1:
                g += f'<line x1="0" x2="{MW}" y1="{Y(la):.1f}" y2="{Y(la):.1f}" stroke="{NLINE}" stroke-width="{0.9 if la == 0 else 0.6}" stroke-dasharray="{"none" if la == 0 else "1 4"}"/>'
        arcs = ""
        for (a, b), n in sorted(moves.items(), key=lambda kv: kv[1]):
            x1, y1 = X(info[a][1]), Y(info[a][0]); x2, y2 = X(info[b][1]), Y(info[b][0])
            dist = math.hypot(x2 - x1, y2 - y1)
            if dist < 1:
                continue
            nx, ny = -(y2 - y1) / dist, (x2 - x1) / dist
            if ny > 0:
                nx, ny = -nx, -ny
            h = min(140, dist * 0.32); cxp, cyp = (x1 + x2) / 2 + nx * h, (y1 + y2) / 2 + ny * h
            col = NEON[region(info[b][2])]
            arcs += f'<path d="M{x1:.1f} {y1:.1f} Q{cxp:.1f} {cyp:.1f} {x2:.1f} {y2:.1f}" fill="none" stroke="{col}" stroke-opacity="{min(0.9, 0.35 + 0.15*n):.2f}" stroke-width="{0.8 + 0.6*min(n, 4):.1f}" stroke-linecap="round"/>'
        nodes = labels = ""
        placed = []
        for k, n in days.items():
            la, lo, cc, label = info[k]; x, y = X(lo), Y(la); r = 1.6 + math.sqrt(n) * 0.55; col = NEON[region(cc)]
            nodes += (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{col}" fill-opacity="0.25"' + tip(f"{label} | {n} days", filt=f"country={cc}") + "/>"
                      f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{max(1.6, r*0.38):.1f}" fill="{col}" pointer-events="none"/>')
            if all(abs(x - px) > 70 or abs(y - py) > 13 for px, py in placed):
                placed.append((x, y))
                anchor, dx = ("end", -8) if x > MW - 110 else ("start", 8)
                labels += f'<text x="{x+dx:.1f}" y="{y+3:.1f}" text-anchor="{anchor}" font-size="9.5" fill="#EEF0EA" stroke="{NIGHT}" stroke-width="3" paint-order="stroke">{esc(label)}<tspan fill="{NSUB}" font-size="8"> {n}d</tspan></text>'
        mapsvg = svg(MW, MH, g + arcs + nodes + f'<g pointer-events="none">{labels}</g>', "Map of moves between places drawn as arcs")
        stays = []
        for s0, s1, k in runs:
            cc = info[k][2]
            if stays and stays[-1]["c"] == cc:
                stays[-1]["e"] = s1
            else:
                stays.append({"s": s0, "e": s1, "c": cc})
        years = sorted({st["s"].year for st in stays})[-6:]
        maxrows = max(8, int((1040 - 300 - MH) / 11.5))
        cols = ""
        for yr in years:
            items = [st for st in stays if st["s"].year == yr]
            more = len(items) - maxrows
            items = items[:maxrows if more <= 0 else maxrows - 1]
            rows = "".join(f'<div style="display:flex;gap:5px;align-items:baseline;line-height:1.25"><i style="width:6px;height:6px;border-radius:50%;background:{NEON[region(st["c"])]};display:inline-block;flex:none"></i>'
                           f'<span style="flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{esc(country_name(st["c"]))}</span><span style="color:{NSUB}">{st["s"]:%b}</span></div>' for st in items)
            if more > 0:
                rows += f'<div style="color:{NSUB}">+{more + 1} more</div>'
            cols += f'<div style="display:flex;flex-direction:column;gap:2px"><div style="font-size:12px;font-weight:700;color:#EEF0EA;border-bottom:1px solid {NLINE};padding-bottom:3px;margin-bottom:2px">{yr}</div>{rows}</div>'
        regs = sorted({region(v[2]) for v in info.values()}, key=list(NEON).index)
        leg = ('<div style="display:flex;flex-wrap:wrap;gap:6px 16px;font-size:10.5px;color:' + NSUB + '">' + "".join(
            f'<span style="display:inline-flex;align-items:center;gap:6px"><i style="width:10px;height:10px;border-radius:50%;background:{NEON[r]};display:inline-block"></i>{r}</span>' for r in regs) + "</div>")
        body = (leg + mapsvg + f'<div style="font-size:11px;color:{NSUB};margin-top:2px">Every stay, in order</div>'
                f'<div style="display:grid;grid-template-columns:repeat({max(len(years), 1)},minmax(0,1fr));gap:14px;font-size:8.6px;color:#D9DED8">{cols}</div>')
        how = "the time zone saved with each night’s sleep" if data.source == "apple" else "where activities started"
        foot = (f"Each arc is a move between two places, read from {how}; thicker arcs were travelled more than once. Dot size shows days spent. "
                "Places are positioned at their time zone’s main city (or the country’s), so a dot stands for anywhere in that zone. "
                "There is no basemap: the dots alone sketch the continents. Days without a location are skipped, so short hops can be missing.")
        first, last = data.places.index.min(), data.places.index.max()
        return [("travel-arcs", page(opts.kicker(f"{first:%b %Y} – {last:%b %Y} · {len(moves)} routes · {len(stays)} stays"),
                                     "The journey, one arc at a time", "Every move between places, one arc each.", body, foot, dark=True, gap=12))]


# ---------------------------------------------------------------- every day, every step
@register
class StepsBarcode(Poster):
    id = "steps_barcode"
    title = "Every day, every step"
    description = "Every day as one bar: height is steps, colour is where you were. One row per year, with your moments labelled."
    group = "Movement"

    @classmethod
    def available(cls, data):
        return (data.has("steps", 60), "Needs at least 60 days of step counts.")

    @classmethod
    def render(cls, data, opts):
        s = data.daily.steps.dropna()
        years = sorted(set(s.index.year))[-9:]
        s = s[s.index.year >= years[0]]
        P = place_info(data).reindex(s.index)
        cap = float(max(20000, round(s.quantile(0.998), -3)))
        x0 = 44; cw = (736 - x0) / 366
        rowh = min(96, 850 / len(years))
        paths = {}
        for d, v in s.items():
            i = years.index(d.year)
            x = x0 + (d.dayofyear - 1) * cw + cw / 2; base = i * rowh + rowh - 12
            hgt = min(v, cap) / cap * (rowh - 20)
            paths.setdefault(P.color.get(d) or REGION_COLORS["Unknown"], []).append(f"M{x:.2f} {base:.1f}v{-hgt:.1f}")
        bars = "".join(f'<path d="{"".join(v)}" stroke="{c}" stroke-width="{cw*0.82:.2f}" fill="none"/>' for c, v in paths.items())
        grid = ""
        for i, y in enumerate(years):
            base = i * rowh + rowh - 12
            grid += (f'<text x="0" y="{base:.1f}" font-size="12" font-weight="700" fill="{INK}">{y}</text>'
                     f'<line x1="{x0}" x2="736" y1="{base+0.5:.1f}" y2="{base+0.5:.1f}" stroke="{LINE}"/>'
                     f'<text x="0" y="{base-14:.1f}" font-size="8.5" fill="{SUB}">{s[s.index.year == y].sum()/1e6:.1f}M</text>')
        for m_, lab in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]):
            grid += f'<text x="{x0 + (pd.Timestamp(2021, m_+1, 1).dayofyear-1)*cw:.1f}" y="{len(years)*rowh+2:.1f}" font-size="9" fill="{SUB}">{lab}</text>'
        # labels: your moments, plus the biggest day
        marks = [(pd.Timestamp(d.strip()), l.strip()) for d, l in opts.events if d.strip()]
        top = s.idxmax()
        where = P.name.get(top)
        marks.append((top, f"{s.max():,.0f} steps" + (f" · {where}" if where and where != "Not recorded" else "")))
        ann, used = "", {}
        for d, label in sorted(marks):
            if d.year not in years:
                continue
            i = years.index(d.year); base = i * rowh + rowh - 12
            x = x0 + (d.dayofyear - 1) * cw + cw / 2
            left = x > 560
            lane = used.get(i, [])
            dy = 0 if all(abs(x - px) > 120 for px in lane) else 11
            lane.append(x); used[i] = lane
            y1 = base - rowh + 16 + dy
            ann += (f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{y1:.1f}" y2="{y1+10:.1f}" stroke="{INK}" stroke-width="0.8"/>'
                    f'<text x="{x - 3 if left else x + 3:.1f}" y="{y1+7:.1f}" text-anchor="{"end" if left else "start"}" font-size="8.5" fill="{INK}" '
                    f'stroke="{BG}" stroke-width="3" paint-order="stroke">{esc(label)}</text>')
        hits = ""
        if opts.interactive:
            for d, v in s.items():
                i = years.index(d.year)
                x = x0 + (d.dayofyear - 1) * cw
                nm = P.name.get(d)
                hits += (f'<rect x="{x:.2f}" y="{i * rowh:.1f}" width="{cw:.2f}" height="{rowh - 12:.1f}" fill="transparent"'
                         + tip(f"{fmt_when(d, '%a %-d %b %Y')} | {v:,.0f} steps" + (f" | {nm}" if nm and nm != "Not recorded" else ""), day=d) + "/>")
        regs = sorted(set(P.region.fillna("Unknown")), key=list(REGION_COLORS).index)
        body = legend(regs) + svg(736, len(years) * rowh + 8, grid + bars + ann + hits, "Daily steps, one bar per day, coloured by region")
        over = int((s > cap).sum())
        foot = (f"Each row is a year; the figure above the year is its total. Bars are capped at {cap:,.0f} steps for scale"
                + (f" ({over} days went higher)" if over else "") + ". "
                + ("Steps are the higher of Watch and iPhone each day. " if data.source == "apple" else "")
                + "Colour comes from the recorded location of each day (plus your home country and trips, if set); grey days have none. "
                + "Labels are the moments you added and the biggest day.")
        return [("every-day-every-step", page(opts.kicker(f"{len(s):,} days, one bar each"), "Every day, every step",
                                              "Bar height is that day’s step count. Colour is where I was.", body, foot))]
