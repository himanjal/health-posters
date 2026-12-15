"""Apple Health export loader.

Reads ``export.zip`` (or the unzipped ``apple_health_export`` folder, or a bare
``export.xml``) in a single streaming pass, so multi-gigabyte exports stay
within a few hundred MB of memory.
"""
from __future__ import annotations

import io
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ..geo import tz_country
from ..model import HealthData, Track

# Apple type -> (daily column, aggregation)
SUM_TYPES = {
    "HKQuantityTypeIdentifierStepCount": "steps",
    "HKQuantityTypeIdentifierDistanceWalkingRunning": "distance_km",
    "HKQuantityTypeIdentifierFlightsClimbed": "flights",
    "HKQuantityTypeIdentifierActiveEnergyBurned": "active_kcal",
}
MEAN_TYPES = {
    "HKQuantityTypeIdentifierRestingHeartRate": "rhr",
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN": "hrv",
    "HKQuantityTypeIdentifierVO2Max": "vo2",
    "HKQuantityTypeIdentifierWalkingSpeed": "walk_speed_kmh",
    "HKQuantityTypeIdentifierBodyMass": "weight_kg",
}
SLEEP = "HKCategoryTypeIdentifierSleepAnalysis"
HEART = "HKQuantityTypeIdentifierHeartRate"
UNIT_FIX = {  # convert to canonical units
    ("distance_km", "mi"): 1.609344, ("distance_km", "m"): 0.001,
    ("walk_speed_kmh", "mi/hr"): 1.609344, ("walk_speed_kmh", "m/s"): 3.6,
    ("weight_kg", "lb"): 0.45359237, ("active_kcal", "kJ"): 1 / 4.184,
}
KIND = {"Hiking": "hiking", "Walking": "walking", "Running": "running", "Cycling": "cycling"}
TS = "%Y-%m-%d %H:%M:%S %z"


class _Source:
    """Uniform access to export.xml and the route files, zipped or not."""

    def __init__(self, path: str):
        self.path = path
        self.zip = zipfile.ZipFile(path) if zipfile.is_zipfile(path) else None
        if self.zip:
            names = self.zip.namelist()
            self.xml = next((n for n in names if n.lower().endswith("export.xml") and "cda" not in n.lower()), None)
            self.routes = {os.path.basename(n): n for n in names if n.lower().endswith(".gpx")}
        else:
            base = path if os.path.isdir(path) else os.path.dirname(path)
            self.xml = path if path.lower().endswith(".xml") else os.path.join(base, "export.xml")
            rd = os.path.join(base, "workout-routes")
            self.routes = {f: os.path.join(rd, f) for f in os.listdir(rd)} if os.path.isdir(rd) else {}
        if not self.xml:
            raise ValueError("No export.xml found: is this an Apple Health export?")

    def open_xml(self):
        return self.zip.open(self.xml) if self.zip else open(self.xml, "rb")

    def open_route(self, name: str):
        p = self.routes.get(os.path.basename(name))
        if p is None:
            return None
        return self.zip.open(p) if self.zip else open(p, "rb")


def _day(s: str) -> str:
    return s[:10]


def load(path: str, progress=lambda msg, frac=None: None) -> HealthData:
    src = _Source(path)
    sums = defaultdict(lambda: defaultdict(float))     # (col) -> {(date, source): value}
    means = defaultdict(lambda: defaultdict(list))     # (col) -> {date: [values]}
    sleep = []                                         # (start, end, tz)
    workouts = []                                      # dicts
    hr_sum = defaultdict(float); hr_n = defaultdict(int)  # (utc ordinal, half-hour) -> sum, count
    hr_off = defaultdict(lambda: defaultdict(int))       # utc ordinal -> {offset hours: count}
    ordc = {}
    other_tz = defaultdict(lambda: defaultdict(int))     # date -> {tz: count} from non-sleep records
    total = src.zip.getinfo(src.xml).file_size if src.zip else os.path.getsize(src.xml)
    fh = src.open_xml()
    counter = _CountingReader(fh)
    n = 0
    cur_workout = None
    root = None
    for event, el in ET.iterparse(counter, events=("start", "end")):
        tag = el.tag
        if event == "start":
            if root is None:
                root = el
            if tag == "Workout":
                cur_workout = {"type": el.get("workoutActivityType", ""), "start": el.get("startDate"),
                               "end": el.get("endDate"), "routes": [], "dist": el.get("totalDistance"),
                               "dist_unit": el.get("totalDistanceUnit"), "meta": {}}
            continue
        if tag == "Record":
            t = el.get("type")
            if t in SUM_TYPES or t in MEAN_TYPES:
                col = SUM_TYPES.get(t) or MEAN_TYPES[t]
                try:
                    v = float(el.get("value"))
                except (TypeError, ValueError):
                    v = None
                if v is not None:
                    v *= UNIT_FIX.get((col, el.get("unit")), 1.0)
                    if t in SUM_TYPES:
                        sums[col][(_day(el.get("startDate")), el.get("sourceName", ""))] += v
                    else:
                        means[col][_day(el.get("startDate"))].append(v)
            elif t == HEART:
                s = el.get("startDate", "")
                try:
                    v = float(el.get("value"))
                    o = (1 if s[20] == "+" else -1) * (int(s[21:23]) * 60 + int(s[23:25]))
                    mins = int(s[11:13]) * 60 + int(s[14:16]) - o
                    day = s[:10]
                    od = ordc.get(day)
                    if od is None:
                        od = ordc[day] = datetime.strptime(day, "%Y-%m-%d").toordinal()
                    od += mins // 1440
                    k = (od, (mins % 1440) // 30)
                    hr_sum[k] += v; hr_n[k] += 1
                    hr_off[od][o / 60] += 1
                except (TypeError, ValueError, IndexError):
                    pass
            elif t == SLEEP:
                val = el.get("value") or ""
                kind = "asleep" if "Asleep" in val else ("inbed" if "InBed" in val else "awake")
                tz = None
                for m in el.iter("MetadataEntry"):
                    if m.get("key") == "HKTimeZone":
                        tz = m.get("value")
                sleep.append((el.get("startDate"), el.get("endDate"), tz, kind))
            if t != SLEEP and len(el):
                # some apps and newer iOS versions stamp other records with a time zone too
                for m in el.iter("MetadataEntry"):
                    if m.get("key") == "HKTimeZone":
                        other_tz[_day(el.get("startDate", ""))][m.get("value")] += 1
            el.clear()
        elif tag == "FileReference" and cur_workout is not None:
            cur_workout["routes"].append(el.get("path", ""))
        elif tag == "MetadataEntry" and cur_workout is not None:
            cur_workout["meta"][el.get("key")] = el.get("value")
        elif tag == "WorkoutStatistics" and cur_workout is not None:
            if el.get("type", "").endswith("DistanceWalkingRunning") and el.get("sum"):
                cur_workout["dist"], cur_workout["dist_unit"] = el.get("sum"), el.get("unit")
        elif tag == "Workout":
            if cur_workout["meta"].get("HKTimeZone"):
                other_tz[_day(cur_workout["start"] or "")][cur_workout["meta"]["HKTimeZone"]] += 5
            workouts.append(cur_workout)
            cur_workout = None
            el.clear()
        elif tag in ("ActivitySummary", "Correlation"):
            el.clear()
        n += 1
        if cur_workout is None and tag in ("Record", "Workout") and n % 5000 == 0:
            root.clear()  # drop finished elements so memory stays flat
        if n % 200000 == 0:
            progress("Reading health records", min(0.85, counter.nread / max(total, 1) * 0.85))
    fh.close()

    data = HealthData(source="apple")
    # ----- daily -----
    cols = {}
    for col, d in sums.items():
        s = pd.Series(d)
        s.index = pd.MultiIndex.from_tuples(s.index, names=["date", "src"])
        # Watch and iPhone both count steps; adding them double-counts, so take the larger.
        cols[col] = s.groupby(level="date").max()
    for col, d in means.items():
        cols[col] = pd.Series({k: float(np.mean(v)) for k, v in d.items()})
    if cols:
        daily = pd.DataFrame(cols)
        daily.index = pd.to_datetime(daily.index)
        data.daily = daily.sort_index()
    # ----- intraday heart rate -----
    if hr_n:
        from datetime import date as _date
        keys = list(hr_n)
        prof = pd.DataFrame({"d": [pd.Timestamp(_date.fromordinal(k[0])) for k in keys], "h": [k[1] for k in keys],
                             "v": [hr_sum[k] / hr_n[k] for k in keys]})
        data.hr_profile = prof.pivot(index="d", columns="h", values="v").sort_index()
        data.hr_offset = pd.Series({pd.Timestamp(_date.fromordinal(d)): max(c, key=c.get) for d, c in hr_off.items()}).sort_index()
    # ----- nights & places -----
    progress("Working out sleep and places", 0.88)
    data.nights, data.places = _nights(sleep)
    if not data.nights.empty and "measure" in data.nights and (data.nights["measure"] == "in bed").any():
        n_ib = int((data.nights["measure"] == "in bed").sum())
        data.notes.append(f"{n_ib} nights had only time in bed (iPhone Bedtime or an older watch), not detected sleep; "
                          "they count as nights, and their hours are time in bed, which runs a little longer than sleep.")
    if data.places.empty:
        data.notes.append("No time zones were saved with sleep, so countries could not be worked out.")
    # ----- routes -----
    progress("Reading GPS routes", 0.9)
    data.tracks = _tracks(src, workouts)
    if not data.tracks:
        data.notes.append("No GPS routes found in the export.")
    data.places = _more_places(data.places, other_tz, data.tracks)
    data.notes += _coverage_notes(data)
    progress("Done", 1.0)
    return data


class _CountingReader(io.RawIOBase):
    def __init__(self, f):
        self.f, self.nread = f, 0

    def readinto(self, b):
        chunk = self.f.read(len(b))
        n = len(chunk)
        b[:n] = chunk
        self.nread += n
        return n

    def readable(self):
        return True


def _more_places(places, other_tz, tracks):
    """Add days placed by time zones on other records, then by GPS route start points.
    Sleep time zones win; GPS fills only days with nothing else."""
    from ..geo import have_geocoder, latlon_countries
    pl = places.copy() if not places.empty else pd.DataFrame(columns=["tz", "country", "how"])
    for day, c in other_tz.items():
        d = pd.Timestamp(day)
        if d in pl.index:
            continue
        tz = max(c, key=c.get)
        cc = tz_country(tz)
        if cc:
            pl.loc[d, ["tz", "country", "how"]] = [tz, cc, "time zone of a record"]
    if tracks and have_geocoder():
        todo = [t for t in tracks if t.date not in pl.index]
        ccs = latlon_countries([(float(t.lat[0]), float(t.lon[0])) for t in todo])
        for t, cc in zip(todo, ccs):
            if cc and t.date not in pl.index:
                pl.loc[t.date, ["tz", "country", "how"]] = [None, cc, "GPS route"]
    return pl.sort_index()


def _coverage_notes(data):
    if data.daily.empty:
        return []
    how = data.places["how"].value_counts() if not data.places.empty else pd.Series(dtype=int)
    known = data.country_by_day().notna()
    by_year = known.groupby(known.index.year).mean()
    parts = ", ".join(f"{y}: {v:.0%}" for y, v in by_year.items())
    notes = [f"Location known for {known.mean():.0%} of days ({parts}). Sources: "
             + ", ".join(f"{n} days from {k}" for k, n in how.items()) + "."]
    from ..geo import have_geocoder
    if data.tracks and not have_geocoder():
        notes.append("GPS routes weren't used for locations: install the optional reverse_geocoder package (pip install 'healthposters[geo]').")
    if known.mean() < 0.7:
        src = ("Apple Health only records where you were through time zones saved with sleep and workouts, and GPS routes."
               if data.source == "apple" else "Garmin records where you were only through activity locations, GPS tracks and the watch’s clock.")
        notes.append(src + " Days with none of these show as “Not recorded”: set a home country and add trips to fill them.")
    return notes


def _union_hours(starts, ends) -> float:
    """Total length of overlapping intervals (Watch and iPhone often both log a night)."""
    iv = sorted(zip(starts, ends))
    total, cur_s, cur_e = 0.0, None, None
    for s, e in iv:
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += (cur_e - cur_s).total_seconds()
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_e is not None:
        total += (cur_e - cur_s).total_seconds()
    return total / 3600


def _nights(sleep):
    """Nights from sleep records. Uses detected sleep ("Asleep") where it exists and
    falls back to time in bed (iPhone Bedtime, older watches) for nights without it.
    Every sleep record's time zone, in bed or asleep, places that night."""
    if not sleep:
        return pd.DataFrame(), pd.DataFrame()
    rows = []
    for s, e, tz, kind in sleep:
        try:
            st, en = datetime.strptime(s, TS), datetime.strptime(e, TS)
        except ValueError:
            continue
        if tz:
            try:
                z = ZoneInfo(tz)
                st, en = st.astimezone(z), en.astimezone(z)
            except Exception:
                tz = None
        rows.append((st.replace(tzinfo=None), en.replace(tzinfo=None), tz, kind))
    df = pd.DataFrame(rows, columns=["t0", "t1", "tz", "kind"])
    df = df[df["t1"] > df["t0"]]
    df["night"] = (df["t0"] - pd.Timedelta(hours=14)).dt.normalize()
    out = []
    for night, grp in df.groupby("night"):
        tzs = grp["tz"].dropna()
        tz = tzs.mode().iat[0] if len(tzs) else None
        use = grp[grp["kind"] == "asleep"]
        measure = "asleep"
        if use.empty:
            use, measure = grp[grp["kind"] == "inbed"], "in bed"
        if use.empty:
            out.append({"night": night, "tz": tz, "asleep_h": np.nan})
            continue
        out.append({"night": night, "onset": use["t0"].min(), "wake": use["t1"].max(), "tz": tz, "measure": measure,
                    "asleep_h": _union_hours(use["t0"], use["t1"])})
    allg = pd.DataFrame(out).set_index("night").sort_index()
    # place of each night -> the day it starts (any sleep record with a time zone counts)
    pl = allg[allg.tz.notna()][["tz"]].copy()
    pl["country"] = pl.tz.map(tz_country)
    pl = pl[pl.country.notna()]
    pl["how"] = "time zone of sleep"
    g = allg[(allg.asleep_h >= 2) & (allg.asleep_h < 15)].copy()
    g["onset_h"] = (g.onset - g.index).dt.total_seconds() / 3600
    g["wake_h"] = (g.wake - g.index).dt.total_seconds() / 3600
    return g, pl


def _parse_gpx(fh):
    lat, lon, ele, tim = [], [], [], []
    for _, el in ET.iterparse(fh, events=("end",)):
        if el.tag.endswith("trkpt"):
            lat.append(float(el.get("lat"))); lon.append(float(el.get("lon")))
            e = t = None
            for c in el:
                if c.tag.endswith("ele"):
                    e = float(c.text)
                elif c.tag.endswith("time"):
                    t = c.text
            ele.append(np.nan if e is None else e); tim.append(t)
            el.clear()
    return np.array(lat), np.array(lon), np.array(ele), tim


def _tracks(src, workouts):
    tracks = []
    used = set()
    for w in workouts:
        kind = next((v for k, v in KIND.items() if k in w["type"]), "other")
        for r in w["routes"]:
            fh = src.open_route(r)
            if fh is None:
                continue
            used.add(os.path.basename(r))
            lat, lon, ele, tim = _parse_gpx(fh)
            fh.close()
            if len(lat) < 20:
                continue
            start = datetime.strptime(w["start"], TS)
            t = Track(id=os.path.basename(r), start=start, kind=kind, lat=lat, lon=lon, ele=ele)
            t.distance_km = t.path_km()
            if np.isfinite(ele).sum() > 10:
                sm = pd.Series(ele).rolling(15, center=True, min_periods=3).median()
                t.ascent_m = float(sm.diff().clip(lower=0).sum())
            tracks.append(t)
    # routes not linked to a workout (older exports)
    for name in sorted(set(src.routes) - used):
        fh = src.open_route(name)
        lat, lon, ele, tim = _parse_gpx(fh)
        fh.close()
        if len(lat) < 20:
            continue
        m = re.search(r"(\d{4}-\d{2}-\d{2})", name)
        start = datetime.fromisoformat(tim[0].replace("Z", "+00:00")) if tim and tim[0] else (
            datetime.fromisoformat(m.group(1)) if m else datetime(1970, 1, 1))
        t = Track(id=name, start=start, kind="other", lat=lat, lon=lon, ele=ele)
        t.distance_km = t.path_km()
        tracks.append(t)
    tracks.sort(key=lambda t: pd.Timestamp(t.start).tz_localize(None) if pd.Timestamp(t.start).tzinfo else pd.Timestamp(t.start))
    return tracks
