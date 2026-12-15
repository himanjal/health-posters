"""Dates written the way people read them ("5 Jan 2025", "7:05pm"), the same on every computer.

``strftime``'s "no leading zero" codes (%-d, %-I) work on Mac and Linux but crash on Windows,
so they're filled in here instead."""
from __future__ import annotations

import pandas as pd


def when(t, fmt: str) -> str:
    t = pd.Timestamp(t)
    for code, val in (("%-d", t.day), ("%-m", t.month), ("%-H", t.hour), ("%-I", t.hour % 12 or 12), ("%-M", t.minute)):
        fmt = fmt.replace(code, str(val))
    return t.strftime(fmt)
