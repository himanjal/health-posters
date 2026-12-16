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
from ..model import HealthData, Track, workout_kind
from ..geo import tzinfo_for

# Apple type -> (daily column, aggregation)
SUM_TYPES = {
    "HKQuantityTypeIdentifierStepCount": "steps",
    "HKQuantityTypeIdentifierDistanceWalkingRunning": "distance_km",
    "HKQuantityTypeIdentifierFlightsClimbed": "flights",
    "HKQuantityTypeIdentifierActiveEnergyBurned": "active_kcal",
    "HKQuantityTypeIdentifierAppleExerciseTime": "exercise_min",
    "HKQuantityTypeIdentifierAppleStandTime": "stand_min",
    "HKQuantityTypeIdentifierTimeInDaylight": "daylight_min",
}
MEAN_TYPES = {
    "HKQuantityTypeIdentifierRestingHeartRate": "rhr",
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN": "hrv",
    "HKQuantityTypeIdentifierVO2Max": "vo2",
    "HKQuantityTypeIdentifierWalkingSpeed": "walk_speed_kmh",
    "HKQuantityTypeIdentifierWalkingStepLength": "step_len_cm",
    "HKQuantityTypeIdentifierWalkingDoubleSupportPercentage": "double_support_pct",
    "HKQuantityTypeIdentifierWalkingAsymmetryPercentage": "asymmetry_pct",
    "HKQuantityTypeIdentifierAppleWalkingSteadiness": "steadiness_pct",
    "HKQuantityTypeIdentifierStairAscentSpeed": "stair_up_ms",
    "HKQuantityTypeIdentifierStairDescentSpeed": "stair_down_ms",
    "HKQuantityTypeIdentifierBodyMass": "weight_kg",
    "HKQuantityTypeIdentifierWalkingHeartRateAverage": "walking_hr",
    "HKQuantityTypeIdentifierHeartRateRecoveryOneMinute": "hr_recovery",
    "HKQuantityTypeIdentifierRespiratoryRate": "resp_rate",
    "HKQuantityTypeIdentifierOxygenSaturation": "spo2",
    "HKQuantityTypeIdentifierAppleSleepingWristTemperature": "wrist_temp",
    "HKQuantityTypeIdentifierEnvironmentalAudioExposure": "audio_db",
}
SLEEP = "HKCategoryTypeIdentifierSleepAnalysis"
HEART = "HKQuantityTypeIdentifierHeartRate"
UNIT_FIX = {  # convert to canonical units
    ("distance_km", "mi"): 1.609344, ("distance_km", "m"): 0.001,
    ("walk_speed_kmh", "mi/hr"): 1.609344, ("walk_speed_kmh", "m/s"): 3.6,
    ("weight_kg", "lb"): 0.45359237, ("active_kcal", "kJ"): 1 / 4.184,
    ("exercise_min", "hr"): 60, ("exercise_min", "s"): 1 / 60, ("stand_min", "hr"): 60, ("stand_min", "s"): 1 / 60,
    ("daylight_min", "hr"): 60, ("daylight_min", "s"): 1 / 60,
    ("step_len_cm", "in"): 2.54, ("step_len_cm", "m"): 100, ("step_len_cm", "ft"): 30.48,
    ("double_support_pct", "%"): 100, ("asymmetry_pct", "%"): 100, ("steadiness_pct", "%"): 100,   # Apple stores these as 0–1
    ("stair_up_ms", "ft/s"): 0.3048, ("stair_down_ms", "ft/s"): 0.3048,
}
STEPS = "HKQuantityTypeIdentifierStepCount"
STAND = "HKCategoryTypeIdentifierAppleStandHour"
STAGE = {"AsleepCore": "core", "AsleepDeep": "deep", "AsleepREM": "rem", "Awake": "awake", "InBed": "inbed"}
ASLEEP = {"core", "deep", "rem", "asleep"}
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


_ORD: dict[str, int] = {}


def _utc(s: str) -> tuple[int, int, float]:
    """'2024-01-01 23:10:00 -0500' -> (UTC day ordinal, minute of the UTC day, offset hours)."""
    o = (1 if s[20] == "+" else -1) * (int(s[21:23]) * 60 + int(s[23:25]))
    mins = int(s[11:13]) * 60 + int(s[14:16]) - o
    day = s[:10]
    od = _ORD.get(day)
    if od is None:
        od = _ORD[day] = datetime.strptime(day, "%Y-%m-%d").toordinal()
    return od + mins // 1440, mins % 1440, o / 60


def _local(s: str | None, tz: str | None):
    """Parse an Apple timestamp and express it in ``tz`` (naive local time)."""
    if not s:
        return None
    try:
        t = datetime.strptime(s, TS)
    except ValueError:
        return None
    z = tzinfo_for(tz)
    if z is not None:
        t = t.astimezone(z)
    return t.replace(tzinfo=None)


def _num(v, unit=None):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return np.nan
    return x


def load(path: str, progress=lambda msg, frac=None: None) -> HealthData:
    src = _Source(path)
    sums = defaultdict(lambda: defaultdict(float))     # (col) -> {(date, source): value}
    means = defaultdict(lambda: defaultdict(list))     # (col) -> {date: [values]}
    sleep = []                                         # (start, end, tz)
    workouts = []                                      # dicts
    hr_sum = defaultdict(float); hr_n = defaultdict(int)  # (utc ordinal, half-hour) -> sum, count
    hr_off = defaultdict(lambda: defaultdict(int))       # utc ordinal -> {offset hours: count}
    from array import array
    hr_t, hr_v = array("d"), array("f")                  # every heart-rate sample: UTC seconds, bpm (for hikes)
    step_h = defaultdict(float)                          # (utc ordinal, hour, source) -> steps
    rings, profile = [], {}
    other_tz = defaultdict(lambda: defaultdict(int))     # date -> {tz: count} from non-sleep records
    stand_min = defaultdict(lambda: defaultdict(int))    # utc ordinal -> {minute past the UTC hour: count}
    daylight = []                                        # (UTC minute start, end) of time-in-daylight records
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
                               "dist_unit": el.get("totalDistanceUnit"), "meta": {},
                               "duration": el.get("duration"), "duration_unit": el.get("durationUnit"),
                               "kcal": el.get("totalEnergyBurned"), "kcal_unit": el.get("totalEnergyBurnedUnit"),
                               "avg_hr": None, "max_hr": None}
            elif tag == "Me":
                profile = {"dob": el.get("HKCharacteristicTypeIdentifierDateOfBirth") or None,
                           "sex": (el.get("HKCharacteristicTypeIdentifierBiologicalSex") or "").replace("HKBiologicalSex", "") or None}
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
                    unit = el.get("unit")
                    v *= UNIT_FIX.get((col, unit), 1.0)
                    if col == "spo2" and v <= 1.0:
                        v *= 100                      # stored as a fraction
                    if col == "wrist_temp" and unit == "degF":
                        v = (v - 32) / 1.8
                    if t in SUM_TYPES:
                        src_name = el.get("sourceName", "")
                        sums[col][(_day(el.get("startDate")), src_name)] += v
                        if col == "daylight_min":
                            try:
                                a, b = _utc(el.get("startDate", "")), _utc(el.get("endDate", ""))
                                daylight.append((a[0] * 1440 + a[1], b[0] * 1440 + b[1]))
                            except (ValueError, IndexError):
                                pass
                        if t == STEPS:
                            try:
                                od, mins, _ = _utc(el.get("startDate", ""))
                                step_h[(od, mins // 60, src_name)] += v
                            except (ValueError, IndexError):
                                pass
                    else:
                        means[col][_day(el.get("startDate"))].append(v)
            elif t == HEART:
                try:
                    v = float(el.get("value"))
                    od, mins, off = _utc(el.get("startDate", ""))
                    k = (od, mins // 30)
                    hr_sum[k] += v; hr_n[k] += 1
                    hr_off[od][off] += 1
                    s_ = el.get("startDate", "")
                    hr_t.append((od - 719163) * 86400 + mins * 60 + int(s_[17:19] or 0)); hr_v.append(v)
                except (TypeError, ValueError, IndexError):
                    pass
            elif t == STAND:
                # the watch's stand hours start on the hour of the local clock, so their
                # minute past the UTC hour tells half- and quarter-hour time zones apart
                try:
                    od, mins, _ = _utc(el.get("startDate", ""))
                    stand_min[od][mins % 60] += 1
                except (ValueError, IndexError):
                    pass
            elif t == SLEEP:
                val = (el.get("value") or "").replace("HKCategoryValueSleepAnalysis", "")
                kind = STAGE.get(val, "asleep" if "Asleep" in val else "awake")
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
            st_type = el.get("type", "")
            if "Distance" in st_type and el.get("sum"):
                if not cur_workout.get("dist_stat") or st_type.endswith("DistanceWalkingRunning"):
                    cur_workout["dist"], cur_workout["dist_unit"], cur_workout["dist_stat"] = el.get("sum"), el.get("unit"), True
            elif st_type.endswith("ActiveEnergyBurned") and el.get("sum"):
                cur_workout["kcal"], cur_workout["kcal_unit"] = el.get("sum"), el.get("unit")
            elif st_type.endswith("HeartRate"):
                cur_workout["avg_hr"], cur_workout["max_hr"] = el.get("average"), el.get("maximum")
        elif tag == "Workout":
            if cur_workout["meta"].get("HKTimeZone"):
                other_tz[_day(cur_workout["start"] or "")][cur_workout["meta"]["HKTimeZone"]] += 5
            workouts.append(cur_workout)
            cur_workout = None
            el.clear()
        elif tag == "ActivitySummary":
            d = el.get("dateComponents")
            if d:
                rings.append({"date": d, "move_kcal": _num(el.get("activeEnergyBurned")), "move_goal": _num(el.get("activeEnergyBurnedGoal")),
                              "exercise_min": _num(el.get("appleExerciseTime")), "exercise_goal": _num(el.get("appleExerciseTimeGoal")),
                              "stand_h": _num(el.get("appleStandHours")), "stand_goal": _num(el.get("appleStandHoursGoal"))})
            el.clear()
        elif tag == "Correlation":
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
    if step_h:
        from datetime import date as _date
        sh = pd.Series(step_h)
        sh.index = pd.MultiIndex.from_tuples(sh.index, names=["d", "h", "src"])
        sh = sh.groupby(level=["d", "h"]).max().unstack("h")   # larger of Watch and iPhone, per hour
        sh.index = [pd.Timestamp(_date.fromordinal(int(d))) for d in sh.index]
        data.steps_hourly = sh.reindex(columns=range(24)).sort_index()
    data.profile = profile
    if stand_min:
        from datetime import date as _date
        data.stand_minute = pd.DataFrame(
            [{"date": pd.Timestamp(_date.fromordinal(od)), "minute": max(c, key=c.get), "n": sum(c.values()),
              "share": max(c.values()) / sum(c.values())} for od, c in stand_min.items()]).set_index("date").sort_index()
    data.sleep_hourly = _sleep_hourly(sleep)
    if daylight:
        D = np.array(daylight, dtype=np.int64) - 719163 * 1440      # ordinal minutes -> minutes since 1970
        data.daylight = pd.DataFrame({"t0": D[:, 0], "t1": D[:, 1]}).drop_duplicates().sort_values("t0").reset_index(drop=True)
    if rings:
        R = pd.DataFrame(rings)
        R["date"] = pd.to_datetime(R["date"], errors="coerce")
        R = R.dropna(subset=["date"]).drop_duplicates("date", keep="last").set_index("date").sort_index()
        data.rings = R[(R.move_kcal.fillna(0) > 0) | (R.stand_h.fillna(0) > 0) | (R.exercise_min.fillna(0) > 0)]
    data.workouts = _workouts(workouts)
    # ----- nights & places -----
    progress("Working out sleep and places", 0.88)
    data.nights, night_pl, data.sleep_segments = _nights(sleep)
    data.places = night_pl[night_pl["country"].notna()] if not night_pl.empty else night_pl
    # time zones that name no country (fixed offsets like GMT+0530, Etc/GMT-8) still give the exact UTC offset
    exact = {}
    if not night_pl.empty:
        for d, tz in night_pl.loc[night_pl["country"].isna(), "tz"].items():
            exact[d] = tz
    for day, c in other_tz.items():
        tz = max(c, key=c.get)
        if not tz_country(tz):
            exact.setdefault(pd.Timestamp(day), tz)
    if not data.nights.empty and "measure" in data.nights and (data.nights["measure"] == "in bed").any():
        n_ib = int((data.nights["measure"] == "in bed").sum())
        data.notes.append(f"{n_ib} nights had only time in bed (iPhone Bedtime or an older watch), not detected sleep; "
                          "they count as nights, and their hours are time in bed, which runs a little longer than sleep.")
    if data.places.empty:
        data.notes.append("No time zones were saved with sleep, so countries could not be worked out.")
    # ----- routes -----
    progress("Reading GPS routes", 0.9)
    data.tracks = _tracks(src, workouts)
    _hike_heart_rate(data.tracks, hr_t, hr_v)
    del hr_t, hr_v
    if not data.tracks:
        data.notes.append("No GPS routes found in the export.")
    data.places = _more_places(data.places, other_tz, data.tracks)
    from .. import clock
    offs = {d: clock.tz_offset(tz, d) for d, tz in exact.items()}
    offs = {d: o for d, o in offs.items() if o is not None}
    if offs:
        data.utc_offset = pd.Series(offs).sort_index()
        n = data.fill_by_offset()
        if n:
            data.notes.append(f"{n} days were placed by a time zone that gives only a UTC offset (like GMT+05:30), "
                              "matched to the country before or after.")
    n, rep = clock.fill(data)
    if n:
        data.notes.append(f"{n} days between two recorded countries were placed by the rhythm of your day (when you move and sleep, in UTC).")
    if clock.describe(rep):
        data.notes.append(clock.describe(rep))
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
    from ..geo import latlon_countries
    pl = places.copy() if not places.empty else pd.DataFrame(columns=["tz", "country", "how"])
    for day, c in other_tz.items():
        d = pd.Timestamp(day)
        if d in pl.index:
            continue
        tz = max(c, key=c.get)
        cc = tz_country(tz)
        if cc:
            pl.loc[d, ["tz", "country", "how"]] = [tz, cc, "time zone of a record"]
    if tracks:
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
    if known.mean() < 0.7:
        src = ("Apple Health only records where you were through time zones saved with sleep and workouts, and GPS routes."
               if data.source == "apple" else "Garmin records where you were only through activity locations, GPS tracks and the watch’s clock.")
        notes.append(src + " Days with none of these show as “Not recorded”: set a home country and add trips to fill them.")
    return notes


def _sleep_hourly(sleep) -> pd.DataFrame:
    """Minutes asleep (or in bed) in each UTC hour: rows UTC dates, columns 0-23.
    Overlapping records (Watch, iPhone, other apps) count once."""
    iv = []
    for s, e, _tz, kind in sleep:
        if kind == "awake":
            continue
        try:
            a, b = _utc(s), _utc(e)
        except (ValueError, IndexError):
            continue
        t0, t1 = a[0] * 1440 + a[1], b[0] * 1440 + b[1]
        if 0 < t1 - t0 < 24 * 60:
            iv.append((t0, t1))
    if not iv:
        return pd.DataFrame()
    iv = np.array(iv, dtype=np.int64)
    base = int(iv[:, 0].min() // 1440)
    n = int(iv[:, 1].max() // 1440) - base + 1
    diff = np.zeros(n * 1440 + 1, dtype=np.int32)
    np.add.at(diff, iv[:, 0] - base * 1440, 1)
    np.add.at(diff, iv[:, 1] - base * 1440, -1)
    on = (np.cumsum(diff[:-1]) > 0).reshape(n, 24, 60).sum(axis=2)
    keep = on.sum(axis=1) > 0
    from datetime import date as _date
    idx = [pd.Timestamp(_date.fromordinal(base + i)) for i in np.flatnonzero(keep)]
    return pd.DataFrame(on[keep], index=idx, columns=range(24))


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
    """Nights from sleep records. Uses detected sleep (any "Asleep" stage) where it
    exists and falls back to time in bed (iPhone Bedtime, older watches) for nights
    without it. Every sleep record's time zone, in bed or asleep, places that night.
    Returns (nights, places, segments)."""
    if not sleep:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
    rows = []
    for s, e, tz, kind in sleep:
        try:
            st, en = datetime.strptime(s, TS), datetime.strptime(e, TS)
        except ValueError:
            continue
        z = tzinfo_for(tz)
        if z is not None:
            st, en = st.astimezone(z), en.astimezone(z)
        else:
            tz = None
        rows.append((st.replace(tzinfo=None), en.replace(tzinfo=None), tz, kind))
    df = pd.DataFrame(rows, columns=["t0", "t1", "tz", "kind"])
    df = df[df["t1"] > df["t0"]]
    df["night"] = (df["t0"] - pd.Timedelta(hours=14)).dt.normalize()
    out = []
    for night, grp in df.groupby("night"):
        tzs = grp["tz"].dropna()
        tz = tzs.mode().iat[0] if len(tzs) else None
        use = grp[grp["kind"].isin(ASLEEP)]
        measure = "asleep"
        if use.empty:
            use, measure = grp[grp["kind"] == "inbed"], "in bed"
        if use.empty:
            out.append({"night": night, "tz": tz, "asleep_h": np.nan})
            continue
        row = {"night": night, "onset": use["t0"].min(), "wake": use["t1"].max(), "tz": tz, "measure": measure,
               "asleep_h": _union_hours(use["t0"], use["t1"])}
        if grp["kind"].isin(["deep", "rem", "core"]).any():
            for stg in ("deep", "rem", "core", "awake"):
                part = grp[grp["kind"] == stg]
                row[f"{stg}_h"] = _union_hours(part["t0"], part["t1"]) if len(part) else 0.0
        out.append(row)
    allg = pd.DataFrame(out).set_index("night").sort_index()
    # place of each night -> the day it starts (any sleep record with a time zone counts)
    pl = allg[allg.tz.notna()][["tz"]].copy()
    pl["country"] = pl.tz.map(tz_country)
    pl["how"] = "time zone of sleep"        # rows without a country still give the night's UTC offset
    g = allg[(allg.asleep_h >= 2) & (allg.asleep_h < 15)].copy()
    g["onset_h"] = (g.onset - g.index).dt.total_seconds() / 3600
    g["wake_h"] = (g.wake - g.index).dt.total_seconds() / 3600
    seg = df[df["night"].isin(g.index)][["night", "t0", "t1", "kind"]].rename(columns={"kind": "stage"})
    staged = set(seg.loc[seg.stage.isin(["deep", "rem", "core"]), "night"])
    # keep stages where the night has them; otherwise the plain asleep / in-bed spans
    # staged nights keep their stages; other nights keep the plain asleep / in-bed spans
    is_staged = seg.night.isin(staged)
    seg = seg[(is_staged & seg.stage.isin(["deep", "core", "rem", "awake"])) | (~is_staged & seg.stage.isin(["asleep", "inbed"]))]
    seg = seg.sort_values(["night", "t0"]).reset_index(drop=True)
    return g, pl, seg


def _workouts(workouts) -> pd.DataFrame:
    rows = []
    for w in workouts:
        tz = w["meta"].get("HKTimeZone")
        st, en = _local(w["start"], tz), _local(w["end"], tz)
        if st is None:
            continue
        name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", (w["type"] or "Other").replace("HKWorkoutActivityType", "")).strip()
        dur = _num(w.get("duration"))
        if w.get("duration_unit") == "s":
            dur /= 60
        elif w.get("duration_unit") in ("hr", "h"):
            dur *= 60
        if not np.isfinite(dur) and en is not None:
            dur = (en - st).total_seconds() / 60
        dist = _num(w.get("dist")) * {"mi": 1.609344, "m": 0.001, "yd": 0.0009144, "km": 1.0}.get(w.get("dist_unit") or "km", 1.0)
        kcal = _num(w.get("kcal")) * (1 / 4.184 if w.get("kcal_unit") == "kJ" else 1.0)
        rows.append({"start": st, "end": en, "date": pd.Timestamp(st).normalize(), "type": name, "kind": workout_kind(name),
                     "duration_min": dur, "distance_km": dist if dist and dist > 0 else np.nan,
                     "kcal": kcal if kcal and kcal > 0 else np.nan, "avg_hr": _num(w.get("avg_hr")),
                     "max_hr": _num(w.get("max_hr")), "tz": tz, "source": "apple"})
    if not rows:
        return pd.DataFrame()
    W = pd.DataFrame(rows).sort_values("start").reset_index(drop=True)
    return W[W.duration_min.fillna(0) > 0]


def _gpx_times(tim):
    """GPX <time> strings -> UTC seconds since 1970 (None if the file has no times)."""
    if not tim or tim[0] is None:
        return None
    t = pd.to_datetime(pd.Series(tim), utc=True, errors="coerce")
    if t.isna().mean() > .2:
        return None
    return (t - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds().interpolate(limit_direction="both").to_numpy()


def _hike_heart_rate(tracks, hr_t, hr_v):
    """Heart rate at each point of each hiking route, from the watch's samples (nearest within
    2 minutes; short gaps filled in). Other activities don't need it, so they're left alone."""
    if not len(hr_t):
        return
    T = np.frombuffer(hr_t, dtype=float)
    V = np.frombuffer(hr_v, dtype=np.float32).astype(float)
    order = np.argsort(T, kind="stable")
    T, V = T[order], V[order]
    for tr in tracks:
        if tr.kind != "hiking" or tr.t is None:
            continue
        a, b = np.searchsorted(T, [tr.t[0] - 300, tr.t[-1] + 300])
        if b - a < 3:
            continue
        tt, vv = T[a:b], V[a:b]
        j = np.clip(np.searchsorted(tt, tr.t), 1, len(tt) - 1)
        near = np.where(np.abs(tt[j - 1] - tr.t) < np.abs(tt[j] - tr.t), j - 1, j)
        hr = np.where(np.abs(tt[near] - tr.t) <= 120, vv[near], np.nan)
        tr.hr = pd.Series(hr).interpolate(limit=300, limit_area="inside").to_numpy()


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


def _metres(v) -> float:
    """A length Apple saved as "2025 cm", "20.3 m" or "66 ft", in metres (NaN if none)."""
    m = re.match(r"\s*([-\d.]+)\s*([a-z]*)", v or "")
    if not m:
        return float("nan")
    return float(m.group(1)) * {"cm": .01, "m": 1, "km": 1000, "ft": .3048, "in": .0254, "mi": 1609.344}.get(m.group(2), 1)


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
            t = Track(id=os.path.basename(r), start=start, kind=kind, lat=lat, lon=lon, ele=ele, t=_gpx_times(tim))
            t.distance_km = t.path_km()
            if len(w["routes"]) == 1:
                t.device_climb_m = _metres(w["meta"].get("HKElevationAscended"))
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
        t = Track(id=name, start=start, kind="other", lat=lat, lon=lon, ele=ele, t=_gpx_times(tim))
        t.distance_km = t.path_km()
        tracks.append(t)
    tracks.sort(key=lambda t: pd.Timestamp(t.start).tz_localize(None) if pd.Timestamp(t.start).tzinfo else pd.Timestamp(t.start))
    return tracks
