"""Garmin Connect export loader ("Export Your Data" zip from Garmin's account page).

The layout this reads (as Garmin documents it; field names vary a little between
export versions, so every field lookup tries several spellings):

    DI_CONNECT/DI-Connect-Wellness/*UDSFile*.json        daily summaries: steps, distance, floors, resting HR
    DI_CONNECT/DI-Connect-Wellness/*sleepData*.json      nights: start/end timestamps, sleep stage seconds
    DI_CONNECT/DI-Connect-Metrics/*MetricsMaxMetData*.json   VO2 max estimates
    DI_CONNECT/DI-Connect-Fitness/*summarizedActivities*.json  activities: type, start, distance, ascent, start lat/lon
    DI_CONNECT/DI-Connect-Uploaded-Files/*.zip           original .fit files (GPS tracks; needs the optional `fitparse`)

Garmin doesn't record a time zone per night the way Apple does, so countries come
from the start coordinates of recorded activities.
"""
from __future__ import annotations

import io
import json
import os
import zipfile
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from ..geo import latlon_countries
from ..model import HealthData, Track, workout_kind

KIND = {"hiking": "hiking", "walking": "walking", "running": "running", "trail_running": "running",
        "cycling": "cycling", "road_biking": "cycling", "mountain_biking": "cycling", "mountaineering": "hiking"}


def _atype(v) -> str:
    if isinstance(v, dict):
        v = v.get("typeKey") or v.get("type") or "other"
    return str(v).lower()


def _get(d: dict, *keys, default=None):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def _ms_to_dt(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000, tz=timezone.utc)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


class _Files:
    def __init__(self, path):
        if zipfile.is_zipfile(path):
            self.z = zipfile.ZipFile(path)
            self.names = self.z.namelist()
        else:
            self.z = None
            self.names = [os.path.join(r, f) for r, _, fs in os.walk(path) for f in fs]

    def match(self, *needles):
        low = lambda n: os.path.basename(n).lower()
        return [n for n in self.names if any(x.lower() in low(n) for x in needles)]

    def read(self, name) -> bytes:
        if self.z:
            return self.z.read(name)
        with open(name, "rb") as f:
            return f.read()

    def json(self, name):
        try:
            return json.loads(self.read(name))
        except Exception:
            return None


def _flatten(obj):
    """Garmin wraps lists in different envelopes; yield the record dicts."""
    if isinstance(obj, list):
        for x in obj:
            if isinstance(x, dict) and len(x) == 1 and isinstance(next(iter(x.values())), list):
                yield from _flatten(next(iter(x.values())))
            elif isinstance(x, dict):
                yield x
            else:
                yield from _flatten(x)
    elif isinstance(obj, dict):
        for v in obj.values():
            if isinstance(v, list):
                yield from _flatten(v)


def load(path: str, progress=lambda msg, frac=None: None) -> HealthData:
    F = _Files(path)
    data = HealthData(source="garmin")
    # ----- daily summaries -----
    progress("Reading daily summaries", 0.1)
    rows = {}
    offsets = {}

    def note_offset(day, local, gmt):
        lt, gt = _ms_to_dt(local), _ms_to_dt(gmt)
        if lt and gt:
            o = round((lt.replace(tzinfo=None) - gt.replace(tzinfo=None)).total_seconds() / 900) / 4
            if -12 <= o <= 14:
                offsets.setdefault(str(day)[:10], []).append(o)
    for name in F.match("UDSFile"):
        for r in _flatten(F.json(name) or []):
            day = _get(r, "calendarDate", "summaryDate")
            if isinstance(day, dict):
                day = day.get("date")
            if not day:
                continue
            day = str(day)[:10]
            note_offset(day, _get(r, "wellnessStartTimeLocal", "startTimeLocal"), _get(r, "wellnessStartTimeGmt", "startTimeGmt"))
            row = rows.setdefault(day, {})
            steps = _get(r, "totalSteps", "steps")
            if steps is not None: row["steps"] = float(steps)
            dist = _get(r, "totalDistanceMeters", "totalDistance")
            if dist is not None: row["distance_km"] = float(dist) / 1000
            fl = _get(r, "floorsAscended")
            if fl is None and _get(r, "floorsAscendedInMeters") is not None:
                fl = float(_get(r, "floorsAscendedInMeters")) / 3.048
            if fl is not None: row["flights"] = float(fl)
            rhr = _get(r, "restingHeartRate", "currentDayRestingHeartRate")
            if rhr: row["rhr"] = float(rhr)
            kcal = _get(r, "activeKilocalories")
            if kcal is not None: row["active_kcal"] = float(kcal)
            mod, vig = _get(r, "moderateIntensityMinutes"), _get(r, "vigorousIntensityMinutes")
            if mod is not None or vig is not None:
                row["exercise_min"] = float(mod or 0) + float(vig or 0)
    for name in F.match("MaxMetData"):
        for r in _flatten(F.json(name) or []):
            day = str(_get(r, "calendarDate", default=""))[:10]
            v = _get(r, "vo2MaxValue", "vo2Max")
            if day and v:
                rows.setdefault(day, {})["vo2"] = float(v)
    for name in F.match("HrvStatus", "hrvData"):
        for r in _flatten(F.json(name) or []):
            day = str(_get(r, "calendarDate", default=""))[:10]
            v = _get(r, "lastNightAvg", "weeklyAvg", "hrvValue")
            if day and v:
                rows.setdefault(day, {})["hrv"] = float(v)
    if rows:
        daily = pd.DataFrame.from_dict(rows, orient="index")
        daily.index = pd.to_datetime(daily.index)
        data.daily = daily.sort_index()
    else:
        data.notes.append("No Garmin daily summary (UDSFile) files found.")
    # ----- sleep -----
    progress("Reading sleep", 0.3)
    nights = []
    for name in F.match("sleepData"):
        for r in _flatten(F.json(name) or []):
            if _get(r, "sleepStartTimestampLocal") is not None and _get(r, "calendarDate"):
                note_offset(_get(r, "calendarDate"), _get(r, "sleepStartTimestampLocal"), _get(r, "sleepStartTimestampGMT"))
            st = _ms_to_dt(_get(r, "sleepStartTimestampLocal", "sleepStartTimestampGMT"))
            en = _ms_to_dt(_get(r, "sleepEndTimestampLocal", "sleepEndTimestampGMT"))
            secs = sum(float(_get(r, k, default=0) or 0) for k in ("deepSleepSeconds", "lightSleepSeconds", "remSleepSeconds"))
            if not st or not en or secs <= 0:
                continue
            st, en = st.replace(tzinfo=None), en.replace(tzinfo=None)
            night = (pd.Timestamp(st) - pd.Timedelta(hours=14)).normalize()
            n = {"night": night, "onset": st, "wake": en, "asleep_h": secs / 3600, "tz": None}
            if _get(r, "remSleepSeconds") is not None:
                n.update(deep_h=float(_get(r, "deepSleepSeconds", default=0) or 0) / 3600, rem_h=float(_get(r, "remSleepSeconds", default=0) or 0) / 3600,
                         core_h=float(_get(r, "lightSleepSeconds", default=0) or 0) / 3600, awake_h=float(_get(r, "awakeSleepSeconds", default=0) or 0) / 3600)
            nights.append(n)
    if nights:
        nd = pd.DataFrame(nights).drop_duplicates("night").set_index("night").sort_index()
        nd = nd[(nd.asleep_h >= 2) & (nd.asleep_h < 15)]
        nd["onset_h"] = (pd.to_datetime(nd.onset) - nd.index).dt.total_seconds() / 3600
        nd["wake_h"] = (pd.to_datetime(nd.wake) - nd.index).dt.total_seconds() / 3600
        data.nights = nd
    # ----- activities & places -----
    progress("Reading activities", 0.5)
    acts = []
    for name in F.match("summarizedActivities"):
        for r in _flatten(F.json(name) or []):
            st = _ms_to_dt(_get(r, "startTimeLocal", "beginTimestamp", "startTimeGmt"))
            if not st:
                continue
            if _get(r, "startTimeGmt") is not None and _get(r, "startTimeLocal") is not None:
                note_offset(st.date().isoformat(), _get(r, "startTimeLocal"), _get(r, "startTimeGmt"))
            dist = _get(r, "distance", default=np.nan)
            # Garmin's summarized export stores distance and elevation in centimetres.
            dur = _get(r, "duration", "elapsedDuration", default=np.nan)
            acts.append({"date": pd.Timestamp(st.replace(tzinfo=None)).normalize(), "start": st,
                         "duration_min": float(dur) / 60000 if dur is not None else np.nan,
                         "kcal": float(_get(r, "calories", default=np.nan) or np.nan),
                         "avg_hr": float(_get(r, "avgHr", "averageHR", default=np.nan) or np.nan),
                         "max_hr": float(_get(r, "maxHr", "maxHR", default=np.nan) or np.nan),
                         "type": _atype(_get(r, "activityType", "sportType", default="other")),
                         "name": _get(r, "name", default=""),
                         "lat": _get(r, "startLatitude", "startLat"), "lon": _get(r, "startLongitude", "startLon"),
                         "distance_km": float(dist) / 1e5 if dist is not None else np.nan,
                         "ascent_m": float(_get(r, "elevationGain", default=np.nan)) / 100})
    if acts:
        W = pd.DataFrame(acts)
        W["start"] = [pd.Timestamp(x).tz_localize(None) if pd.Timestamp(x).tzinfo else pd.Timestamp(x) for x in W.start]
        W["end"] = W.start + pd.to_timedelta(W.duration_min.fillna(0), unit="m")
        W["type"] = W["type"].str.replace("_", " ").str.title()
        W["kind"] = W["type"].map(workout_kind)
        W["tz"] = None
        W["source"] = "garmin"
        data.workouts = W[["start", "end", "date", "type", "kind", "duration_min", "distance_km", "kcal", "avg_hr", "max_hr", "tz", "source"]] \
            .sort_values("start").reset_index(drop=True)
        A = pd.DataFrame(acts)
        A = A[A.lat.notna() & A.lon.notna()]
        if len(A):
            A["country"] = latlon_countries([(float(a), float(b)) for a, b in zip(A.lat, A.lon)])
            A = A[A.country.notna()]
            pl = A.groupby("date").country.agg(lambda s: s.mode().iat[0]).to_frame()
            pl["tz"] = None
            pl["how"] = "activity start location"
            data.places = pl
            data.notes.append("Countries come from where recorded activities started, so days between activities are filled only when the activities on both sides agree.")
    # ----- GPS tracks from FIT files -----
    progress("Reading GPS tracks", 0.7)
    data.tracks = _fit_tracks(F, acts)
    if not data.tracks:
        data.notes.append("No GPS tracks read. Install the optional `fitparse` package to read Garmin .fit files.")
    else:
        pl = data.places if not data.places.empty else pd.DataFrame(columns=["country", "tz", "how"])
        todo = [t for t in data.tracks if t.date not in pl.index]
        for t, cc in zip(todo, latlon_countries([(float(t.lat[0]), float(t.lon[0])) for t in todo])):
            if cc and t.date not in pl.index:
                pl.loc[t.date, ["country", "tz", "how"]] = [cc, None, "GPS track"]
        data.places = pl.sort_index()
    if offsets:
        data.utc_offset = pd.Series({pd.Timestamp(k): max(set(v), key=v.count) for k, v in offsets.items()}).sort_index()
        n = data.fill_by_offset()
        if n:
            data.notes.append(f"{n} days between trips were placed because the watch’s clock matched the country before or after.")
    from .apple import _coverage_notes
    data.notes += _coverage_notes(data)
    progress("Done", 1.0)
    return data


def _fit_tracks(F, acts):
    try:
        from fitparse import FitFile  # optional dependency
    except Exception:
        return []
    tracks = []
    blobs = []
    for name in F.names:
        low = name.lower()
        if low.endswith(".fit"):
            blobs.append((os.path.basename(name), F.read(name)))
        elif low.endswith(".zip") and "uploaded" in low:
            try:
                inner = zipfile.ZipFile(io.BytesIO(F.read(name)))
                blobs += [(os.path.basename(n), inner.read(n)) for n in inner.namelist() if n.lower().endswith(".fit")]
            except zipfile.BadZipFile:
                continue
    semi = 180 / 2 ** 31
    for fname, blob in blobs:
        try:
            ff = FitFile(io.BytesIO(blob))
            lat, lon, ele, t0, sport, ts, hrs = [], [], [], None, "other", [], []
            for m in ff.get_messages(["record", "sport", "session"]):
                if m.name in ("sport", "session"):
                    s = m.get_value("sport")
                    if s:
                        sport = KIND.get(str(s).lower(), "other")
                    continue
                v = {f.name: f.value for f in m}
                if v.get("position_lat") is None:
                    continue
                lat.append(v["position_lat"] * semi); lon.append(v["position_long"] * semi)
                ele.append(v.get("enhanced_altitude") or v.get("altitude") or np.nan)
                t0 = t0 or v.get("timestamp")
                stamp = v.get("timestamp")
                ts.append(pd.Timestamp(stamp, tz="UTC").timestamp() if stamp is not None else np.nan)
                hrs.append(v.get("heart_rate") if v.get("heart_rate") is not None else np.nan)
            if len(lat) < 20:
                continue
            tt = pd.Series(ts, dtype=float).interpolate(limit_direction="both").to_numpy()
            t = Track(id=fname, start=t0, kind=sport, lat=np.array(lat), lon=np.array(lon), ele=np.array(ele, dtype=float),
                      t=tt if np.isfinite(tt).all() else None, hr=np.array(hrs, dtype=float))
            t.distance_km = t.path_km()
            sm = pd.Series(t.ele).rolling(15, center=True, min_periods=3).median()
            t.ascent_m = float(sm.diff().clip(lower=0).sum())
            tracks.append(t)
        except Exception:
            continue
    tracks.sort(key=lambda t: pd.Timestamp(t.start).tz_localize(None) if pd.Timestamp(t.start).tzinfo else pd.Timestamp(t.start))
    return tracks
