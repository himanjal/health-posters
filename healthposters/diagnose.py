"""Explain what an export contains on days with no location.

``healthposters diagnose export.zip`` lists every stretch without a recorded
location and, for each, which kinds of records exist on those days: record
types, the apps and devices that wrote them, sleep records (and whether they
carry a time zone), workouts and GPS routes, and every metadata key seen.
It prints counts and names only, never health values, so the output is safe to share.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime
from collections import Counter, defaultdict

import pandas as pd

from .loaders import detect, load
from .geo import tzinfo_for
from .loaders.apple import _Source


def _scan_apple(path, ranges):
    """One streaming pass collecting record facts for the dates in ``ranges``."""
    days = set()
    for a, b in ranges:
        days |= {d.strftime("%Y-%m-%d") for d in pd.date_range(a, b)}
    facts = defaultdict(lambda: {"types": Counter(), "sources": Counter(), "meta": Counter(), "sleep": Counter(),
                                 "workouts": Counter(), "routes": 0, "tz": Counter()})
    src = _Source(path)
    fh = src.open_xml()
    root = None
    cur = None
    n = 0
    for event, el in ET.iterparse(fh, events=("start", "end")):
        if event == "start":
            if root is None:
                root = el
            if el.tag == "Workout":
                d = (el.get("startDate") or "")[:10]
                cur = d if d in days else None
                if cur:
                    facts[d]["workouts"][el.get("workoutActivityType", "").replace("HKWorkoutActivityType", "")] += 1
            continue
        tag = el.tag
        if tag == "Record":
            d = (el.get("startDate") or "")[:10]
            if el.get("type", "").endswith("SleepAnalysis"):
                # a night belongs to the evening it starts, in the time zone it was slept in
                tz = next((m.get("value") for m in el.iter("MetadataEntry") if m.get("key") == "HKTimeZone"), None)
                try:
                    t = pd.Timestamp(datetime.strptime(el.get("startDate", ""), "%Y-%m-%d %H:%M:%S %z"))
                    z = tzinfo_for(tz)
                    if z is not None:
                        t = t.tz_convert(z)
                    d = (t.tz_localize(None) - pd.Timedelta(hours=14)).strftime("%Y-%m-%d")
                except (ValueError, TypeError):
                    pass
            if d in days:
                f = facts[d]
                t = el.get("type", "").replace("HKQuantityTypeIdentifier", "").replace("HKCategoryTypeIdentifier", "")
                f["types"][t] += 1
                f["sources"][el.get("sourceName", "?")] += 1
                keys = []
                for m in el.iter("MetadataEntry"):
                    keys.append(m.get("key"))
                    f["meta"][m.get("key")] += 1
                    if m.get("key") == "HKTimeZone":
                        f["tz"][m.get("value")] += 1
                if t == "SleepAnalysis":
                    v = (el.get("value") or "").replace("HKCategoryValueSleepAnalysis", "")
                    f["sleep"][f"{v} ({'with' if 'HKTimeZone' in keys else 'no'} time zone)"] += 1
            el.clear()
        elif tag == "FileReference" and cur:
            facts[cur]["routes"] += 1
        elif tag == "MetadataEntry" and cur:
            facts[cur]["meta"][f"workout:{el.get('key')}"] += 1
            if el.get("key") == "HKTimeZone":
                facts[cur]["tz"][el.get("value")] += 1
        elif tag == "Workout":
            cur = None
            el.clear()
        n += 1
        if cur is None and tag in ("Record", "Workout") and n % 5000 == 0:
            root.clear()
    fh.close()
    return facts


def diagnose(path, home=None, trips=None, min_days=3, only=None, print_fn=print):
    data = load(path).with_places(home, trips or [])
    gaps = data.place_gaps(min_days=min_days)
    if only:
        a, b = only
        gaps = [g for g in gaps if g["end"] >= a and g["start"] <= b] or [{"start": a, "end": b, "days": (pd.Timestamp(b) - pd.Timestamp(a)).days + 1,
                                                                              "basis": "asked", "filled_as": None, "before": None, "after": None, "steps": float("nan")}]
    kind = detect(path)
    for n in data.notes:
        print_fn("• " + n)
    known = data.country_by_day()
    print_fn(f"\nDays: {len(known)}, without a country: {int(known.isna().sum())}"
             + ("" if home else "  (add --home XX to count likely-home days as your home country)"))
    print_fn(f"{len(gaps)} stretches without a recorded location ({kind} export)\n")
    if not gaps:
        return
    facts = _scan_apple(path, [(g["start"], g["end"]) for g in gaps]) if kind == "apple" else {}
    for g in sorted(gaps, key=lambda g: g["start"]):
        rng = pd.date_range(g["start"], g["end"])
        agg = {"types": Counter(), "sources": Counter(), "meta": Counter(), "sleep": Counter(), "workouts": Counter(), "routes": 0, "tz": Counter()}
        active = 0
        for d in rng:
            f = facts.get(d.strftime("%Y-%m-%d"))
            if not f:
                continue
            active += 1
            for k in ("types", "sources", "meta", "sleep", "workouts", "tz"):
                agg[k].update(f[k])
            agg["routes"] += f["routes"]
        print_fn(f"── {g['start']} → {g['end']}  ({g['days']} days, between {g.get('before') or '?'} and {g.get('after') or '?'}; "
                 f"now {'counted as ' + g['filled_as'] if g.get('filled_as') else 'not counted'})")
        h = g.get("clock")
        if h:
            names = {"stand": "watch stand hours", "sun": "daylight", "rhythm": "daily rhythm", "ruled": "ruled out day by day"}
            print_fn(f"   clues ({', '.join(names[e] for e in h['evidence'])}): "
                     + (f"{h['label']}; " if h.get("label") else "")
                     + ("ruled out the country before and after; " if h["away"] else "")
                     + (f"possible: {', '.join(h['guess'])}" + (f" and {h['n_possible'] - len(h['guess'])} more" if h["n_possible"] > len(h["guess"]) else "")
                        if h["n_possible"] else "no country fits all of them"))
        if kind != "apple":
            print_fn("   (record-level details are only available for Apple exports)\n")
            continue
        print_fn(f"   days with any records: {active}/{len(rng)}")
        print_fn("   sleep records (by local night): " + (", ".join(f"{v}× {k}" for k, v in agg["sleep"].most_common()) or "none"))
        print_fn("   workouts: " + (", ".join(f"{v}× {k}" for k, v in agg["workouts"].most_common()) or "none")
                 + (f"; {agg['routes']} with GPS routes" if agg["routes"] else ""))
        print_fn("   written by: " + (", ".join(f"{k} ({v})" for k, v in agg["sources"].most_common(6)) or "nothing"))
        print_fn("   record types: " + (", ".join(f"{k} ({v})" for k, v in agg["types"].most_common(8)) or "none"))
        if agg["tz"]:
            from .geo import tz_country, tz_fixed_offset
            print_fn("   time zones on records: " + ", ".join(
                f"{k} ({v}× → {tz_country(k) or ('offset only' if tz_fixed_offset(k) is not None else 'not recognised')})"
                for k, v in agg["tz"].most_common(6)))
        print_fn("   metadata keys: " + (", ".join(k for k, _ in agg["meta"].most_common(12)) or "none"))
        hint = []
        if not agg["sleep"]:
            hint.append("no sleep logged (watch off at night?)")
        elif not any("with time zone" in k for k in agg["sleep"]):
            hint.append("sleep logged without a time zone")
        if agg["workouts"] and not agg["routes"]:
            hint.append("workouts without GPS")
        if hint:
            print_fn("   → " + "; ".join(hint))
        print_fn("")
