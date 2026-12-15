"""Google Maps Timeline as an extra location source.

Health exports have no location history, but Google Maps Timeline does. This
reads any of Google's formats and returns one country per day:

* Phone export (2024+): Google Maps → your picture → Your Timeline → ⋮ → Export
  Timeline data → ``Timeline.json`` (``semanticSegments`` / ``rawSignals``), or the
  iOS list form with ``geo:lat,lng`` strings.
* Google Takeout: ``Semantic Location History/YYYY/YYYY_MONTH.json``
  (``timelineObjects``) and ``Records.json`` (``locations``), zipped or not.

Coordinates become countries offline with the optional ``reverse_geocoder`` package.
"""
from __future__ import annotations

import json
import os
import re
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone

import pandas as pd

from ..geo import have_geocoder, latlon_countries

_NUM = re.compile(r"-?\d+(?:\.\d+)?")


def _latlng(v):
    """Parse '40.7°, -74.0°', 'geo:40.7,-74.0', {'latitudeE7':..}, {'latLng': ...}."""
    if v is None:
        return None
    if isinstance(v, dict):
        if "latitudeE7" in v and "longitudeE7" in v:
            return v["latitudeE7"] / 1e7, v["longitudeE7"] / 1e7
        for k in ("latLng", "LatLng", "placeLocation", "point", "location"):
            if k in v:
                return _latlng(v[k])
        return None
    if isinstance(v, str):
        nums = _NUM.findall(v.replace("geo:", ""))
        if len(nums) >= 2:
            la, lo = float(nums[0]), float(nums[1])
            if -90 <= la <= 90 and -180 <= lo <= 180:
                return la, lo
    return None


def _when(v):
    """ISO string or epoch ms -> (local date string, utc offset hours or None)."""
    if v is None:
        return None, None
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            dt = datetime.fromtimestamp(int(v) / 1000, tz=timezone.utc)
            return dt.date().isoformat(), None
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        off = dt.utcoffset().total_seconds() / 3600 if dt.tzinfo and str(v)[-1] != "Z" else None
        return dt.date().isoformat(), off
    except (ValueError, OSError):
        return None, None


def _points(obj, out):
    """Collect (date, offset, lat, lng, weight) from any Google timeline structure."""
    if isinstance(obj, list):
        for x in obj:
            _points(x, out)
        return
    if not isinstance(obj, dict):
        return
    # new phone export: semanticSegments
    if "semanticSegments" in obj or "rawSignals" in obj:
        for seg in obj.get("semanticSegments", []):
            _segment(seg, out)
        for sig in obj.get("rawSignals", []):
            pos = sig.get("position") if isinstance(sig, dict) else None
            if pos:
                d, off = _when(pos.get("timestamp"))
                ll = _latlng(pos.get("LatLng") or pos.get("latLng"))
                if d and ll:
                    out.append((d, off, *ll, 1))
        return
    if "timelineObjects" in obj:  # Takeout semantic history
        for t in obj["timelineObjects"]:
            pv, act = t.get("placeVisit"), t.get("activitySegment")
            if pv:
                d, off = _when((pv.get("duration") or {}).get("startTimestamp") or (pv.get("duration") or {}).get("startTimestampMs"))
                ll = _latlng(pv.get("location"))
                if d and ll:
                    out.append((d, off, *ll, 5))
            if act:
                d, off = _when((act.get("duration") or {}).get("startTimestamp") or (act.get("duration") or {}).get("startTimestampMs"))
                ll = _latlng(act.get("startLocation"))
                if d and ll:
                    out.append((d, off, *ll, 2))
        return
    if "locations" in obj and isinstance(obj["locations"], list):  # Takeout Records.json
        for p in obj["locations"]:
            d, off = _when(p.get("timestamp") or p.get("timestampMs"))
            ll = _latlng(p)
            if d and ll:
                out.append((d, off, *ll, 1))
        return
    if "startTime" in obj:  # iOS list form, or a bare segment
        _segment(obj, out)


def _segment(seg, out):
    d, off = _when(seg.get("startTime"))
    if seg.get("startTimeTimezoneUtcOffsetMinutes") is not None:
        off = seg["startTimeTimezoneUtcOffsetMinutes"] / 60
    if not d:
        return
    if "visit" in seg:
        ll = _latlng(((seg["visit"] or {}).get("topCandidate") or {}).get("placeLocation"))
        if ll:
            out.append((d, off, *ll, 5))
    if "activity" in seg:
        ll = _latlng((seg["activity"] or {}).get("start"))
        if ll:
            out.append((d, off, *ll, 2))
    for p in seg.get("timelinePath", []) or []:
        ll = _latlng(p.get("point"))
        pd_, poff = _when(p.get("time")) if p.get("time") else (d, off)
        if ll and pd_:
            out.append((pd_, poff, *ll, 1))


def _json_blobs(path):
    if zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        for n in z.namelist():
            if n.lower().endswith(".json"):
                yield n, z.read(n)
    elif os.path.isdir(path):
        for r, _, fs in os.walk(path):
            for f in fs:
                if f.lower().endswith(".json"):
                    with open(os.path.join(r, f), "rb") as fh:
                        yield f, fh.read()
    else:
        with open(path, "rb") as fh:
            yield os.path.basename(path), fh.read()


def load_timeline(path) -> pd.DataFrame:
    """One row per day: country (ISO2), utc_offset (hours, if known), how."""
    if not have_geocoder():
        raise RuntimeError("Reading Google Timeline needs the reverse_geocoder package: pip install 'healthposters[geo]'")
    pts = []
    for _, blob in _json_blobs(path):
        try:
            _points(json.loads(blob), pts)
        except (ValueError, UnicodeDecodeError):
            continue
    if not pts:
        raise ValueError("No locations found. Is this a Google Maps Timeline export (Timeline.json or Takeout)?")
    # cut work: per day keep up to 6 distinct rounded locations, weighted
    per_day = defaultdict(Counter)
    offs = defaultdict(Counter)
    for d, off, la, lo, w in pts:
        per_day[d][(round(la, 1), round(lo, 1))] += w
        if off is not None:
            offs[d][off] += w
    keys = [(d, ll) for d, c in per_day.items() for ll, _ in c.most_common(6)]
    ccs = latlon_countries([ll for _, ll in keys])
    votes = defaultdict(Counter)
    for (d, ll), cc in zip(keys, ccs):
        if cc:
            votes[d][cc] += per_day[d][ll]
    rows = {pd.Timestamp(d): {"country": c.most_common(1)[0][0],
                              "utc_offset": (offs[d].most_common(1)[0][0] if offs[d] else None),
                              "tz": None, "how": "Google Timeline"} for d, c in votes.items()}
    return pd.DataFrame.from_dict(rows, orient="index").sort_index()
