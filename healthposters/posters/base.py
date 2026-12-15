"""Shared poster plumbing: theme, page frame, SVG helpers and the poster registry.

A poster module calls ``@register`` on a class with ``id``, ``title``,
``description``, ``available(data)`` and ``render(data, opts)``. ``render``
returns a list of ``(slug, html)`` pages, so one poster type can make several
pages (one per year, say).
"""
from __future__ import annotations

import html as _html
import math
from dataclasses import dataclass, field

import pandas as pd

from ..geo import REGION_COLORS, country_name, region

W, H = 816, 1088            # 18x24 in at ~45 px/in; renderer scales to 300 DPI
INK, SUB, BG, LINE, ACC, PANEL = "#1F2A26", "#5E6660", "#F4F0E8", "#DCD5C6", "#D2572B", "#E7E0D2"
NIGHT, NSUB, NLINE = "#0E1A22", "#9AA7AE", "#24343E"
FONT = "'DM Sans','Inter','Helvetica Neue',Arial,sans-serif"
esc = _html.escape
REGISTRY: dict[str, type] = {}


def register(cls):
    REGISTRY[cls.id] = cls
    return cls


@dataclass
class Options:
    units: str = "imperial"                 # "imperial" | "metric"
    person: str = ""                        # shown in kickers, e.g. "Himanjal"
    chapters: list[tuple[str, str, str]] = field(default_factory=list)  # (name, start, end) for Chapters
    events: list[tuple[str, str]] = field(default_factory=list)          # (date, label) moments to mark on timelines

    def dist(self, km: float) -> float:
        return km / 1.609344 if self.units == "imperial" else km

    @property
    def dist_unit(self) -> str:
        return "mi" if self.units == "imperial" else "km"

    def height(self, m: float) -> float:
        return m * 3.28084 if self.units == "imperial" else m

    @property
    def height_unit(self) -> str:
        return "ft" if self.units == "imperial" else "m"

    def kicker(self, text: str) -> str:
        return f"{esc(self.person)} · {text}" if self.person else text


def f0(n) -> str:
    return f"{n:,.0f}"


def legend(regions: list[str], dark: bool = False) -> str:
    c = NSUB if dark else SUB
    return (f'<div style="display:flex;flex-wrap:wrap;gap:6px 16px;font-size:10.5px;color:{c}">' + "".join(
        f'<span style="display:inline-flex;align-items:center;gap:6px"><i style="width:10px;height:10px;border-radius:50%;'
        f'background:{REGION_COLORS[r]};display:inline-block"></i>{"Location not recorded" if r == "Unknown" else r}</span>'
        for r in regions) + "</div>")


def page(kicker: str, title: str, sub: str, body: str, foot: str, dark=False, gap=14, title_size=54) -> str:
    bg, ink, sc = (NIGHT, "#EEF0EA", NSUB) if dark else (BG, INK, SUB)
    return f'''<div class="poster" style="width:{W}px;height:{H}px;box-sizing:border-box;padding:44px 40px 30px;background:{bg};color:{ink};font-family:{FONT};display:flex;flex-direction:column;gap:{gap}px;overflow:hidden;position:relative">
<div style="display:flex;flex-direction:column;gap:6px">
<div style="font-size:11px;letter-spacing:0.14em;text-transform:uppercase;color:{sc}">{kicker}</div>
<h1 style="margin:0;font-size:{title_size}px;font-weight:700;letter-spacing:-0.035em;line-height:1">{title}</h1>
<div style="font-size:15px;font-weight:500;line-height:1.35">{sub}</div>
</div>
{body}
<div style="margin-top:auto;font-size:8.5px;color:{sc};line-height:1.45">{foot}</div>
</div>'''


def svg(w, h, inner, label) -> str:
    return (f'<svg viewBox="0 0 {w:.0f} {h:.0f}" width="{w:.0f}" height="{h:.0f}" role="img" aria-label="{esc(label)}" '
            f'style="display:block;font-family:{FONT};overflow:visible">{inner}</svg>')


def month_labels(x0: float, cw: float, y: float) -> str:
    out = ""
    for m, lab in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]):
        x = x0 + (pd.Timestamp(2021, m + 1, 1).dayofyear - 1) * cw
        out += f'<text x="{x:.1f}" y="{y:.1f}" font-size="9" fill="{SUB}">{lab}</text>'
    return out


def place_info(data):
    """Per-day country, region and colour for every day in data.daily."""
    c = data.country_by_day()
    df = pd.DataFrame({"country": c})
    df["region"] = [region(x) if isinstance(x, str) else "Unknown" for x in df.country]
    df["color"] = df.region.map(REGION_COLORS)
    df["name"] = [country_name(x) if isinstance(x, str) else "Not recorded" for x in df.country]
    return df


def track_days(data) -> set:
    out = set()
    for t in data.tracks:
        out.add(t.date)
    return out


class Poster:
    id = "base"
    title = ""
    description = ""

    @classmethod
    def available(cls, data) -> tuple[bool, str]:
        return True, ""

    @classmethod
    def render(cls, data, opts: Options) -> list[tuple[str, str]]:
        raise NotImplementedError
