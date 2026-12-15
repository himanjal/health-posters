"""Detect the export type and load it into a HealthData."""
from __future__ import annotations

import os
import zipfile

from ..model import HealthData


def detect(path: str) -> str:
    if os.path.isdir(path):
        names = []
        for root, _, files in os.walk(path):
            names += [os.path.join(root, f) for f in files]
            if len(names) > 5000:
                break
    elif zipfile.is_zipfile(path):
        names = zipfile.ZipFile(path).namelist()
    else:
        names = [path]
    low = [n.lower() for n in names]
    if any(n.endswith("export.xml") for n in low):
        return "apple"
    if any("di_connect" in n or "di-connect" in n or "udsfile" in n or "summarizedactivities" in n for n in low):
        return "garmin"
    raise ValueError("Couldn't recognise this file as an Apple Health or Garmin export.")


def load(path: str, progress=lambda msg, frac=None: None) -> HealthData:
    kind = detect(path)
    if kind == "apple":
        from .apple import load as f
    else:
        from .garmin import load as f
    return f(path, progress=progress)
