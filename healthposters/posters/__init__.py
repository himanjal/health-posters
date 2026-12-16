"""Poster registry. Import a module here to make its posters available."""
from __future__ import annotations

from .base import REGISTRY, Options
from . import core, more, fitness, rhythms, activity, walking  # noqa: F401  (registers the posters)

# The order posters appear in (results page, downloads, dashboard): the most striking first,
# the year-by-year "wrapped" pages last. A poster not listed here goes just before "wrapped".
ORDER = ["steps_by_country", "day_by_country", "steps_barcode", "travel_arcs", "sleep_by_country", "sleep_stages",
         "workouts", "fitness", "walking", "heart_clock",
         "nights", "light_paintings", "week_clock", "tree_rings", "resting_hr", "calendar", "rings", "records",
         "relations", "chapters", "wrapped"]


def ordered() -> list[tuple[str, type]]:
    """Registered posters in display order."""
    last = ORDER.index("wrapped")
    rank = lambda pid: ORDER.index(pid) if pid in ORDER else last - 0.5
    return sorted(REGISTRY.items(), key=lambda kv: rank(kv[0]))


def catalogue(data) -> list[dict]:
    """Every registered poster with whether this data can make it."""
    out = []
    for pid, cls in ordered():
        ok, why = cls.available(data)
        out.append({"id": pid, "title": cls.title, "description": cls.description, "group": cls.group,
                    "available": bool(ok), "reason": "" if ok else why})
    return out


def generate(data, opts: Options | None = None, ids: list[str] | None = None) -> list[tuple[str, str]]:
    """Render posters to HTML fragments. Returns [(slug, html), ...]."""
    opts = opts or Options()
    pages = []
    for pid, cls in ordered():
        if ids and pid not in ids:
            continue
        ok, _ = cls.available(data)
        if ok:
            pages += cls.render(data, opts)
    return pages


def render_one(data, opts: Options, pid: str) -> list[tuple[str, str]]:
    """Render a single poster; raises KeyError for an unknown id and ValueError (with
    the reason) when this data can't make it."""
    cls = REGISTRY[pid]
    ok, why = cls.available(data)
    if not ok:
        raise ValueError(why)
    return cls.render(data, opts)
