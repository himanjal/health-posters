"""Poster registry. Import a module here to make its posters available."""
from __future__ import annotations

from .base import REGISTRY, Options
from . import core, more, fitness, rhythms, activity  # noqa: F401  (registers the posters)


def catalogue(data) -> list[dict]:
    """Every registered poster with whether this data can make it."""
    out = []
    for pid, cls in REGISTRY.items():
        ok, why = cls.available(data)
        out.append({"id": pid, "title": cls.title, "description": cls.description, "group": cls.group,
                    "available": bool(ok), "reason": "" if ok else why})
    return out


def generate(data, opts: Options | None = None, ids: list[str] | None = None) -> list[tuple[str, str]]:
    """Render posters to HTML fragments. Returns [(slug, html), ...]."""
    opts = opts or Options()
    pages = []
    for pid, cls in REGISTRY.items():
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
