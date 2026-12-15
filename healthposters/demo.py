"""A realistic, entirely made-up Apple Health export for trying the app and for the docs.

``make_demo("sample.zip")`` writes about four years of a fictional person's data:
home in New York with trips abroad, a running habit that starts in 2023, an
injury in 2024, seasons, weekends, jet lag, sleep stages, workouts with GPS
routes, and activity rings. No real person's data is involved.
"""
from __future__ import annotations

from .dates import when as fmt_when
import math
import random
import zipfile
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .sun import elevation

HOME = ("America/New_York", 40.73, -73.99)
TRIPS = [  # start, end, tz, lat, lon, label
    ("2022-06-18", "2022-07-02", "Europe/Rome", 46.54, 11.87, "Dolomites"),
    ("2022-11-20", "2022-11-27", "America/Los_Angeles", 37.77, -122.42, "San Francisco"),
    ("2023-04-08", "2023-04-19", "Asia/Tokyo", 35.68, 139.69, "Japan"),
    ("2023-12-16", "2024-01-06", "Asia/Kolkata", 28.61, 77.21, "India"),
    ("2024-01-07", "2024-01-14", "Asia/Kathmandu", 27.71, 85.32, "Nepal"),
    ("2024-09-05", "2024-09-15", "Europe/Lisbon", 38.72, -9.14, "Portugal"),
    ("2025-02-14", "2025-02-23", "America/Mexico_City", 19.43, -99.13, "Mexico"),
    ("2025-07-03", "2025-07-20", "Europe/Zurich", 46.02, 7.75, "Switzerland"),
]
START, END = date(2022, 1, 1), date(2025, 11, 30)
RUNNING_FROM = date(2023, 3, 1)
INJURY = (date(2024, 5, 20), date(2024, 7, 5))
EVENTS = [("2023-03-01", "Started running"), ("2024-05-20", "Knee injury"), ("2025-04-27", "First half marathon")]


def _place(d: date):
    for a, b, tz, la, lo, lab in TRIPS:
        if date.fromisoformat(a) <= d <= date.fromisoformat(b):
            return tz, la, lo, lab
    return HOME[0], HOME[1], HOME[2], "home"


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S %z")


def _gpx(points, start: datetime) -> str:
    pts = "".join(f'<trkpt lat="{la:.6f}" lon="{lo:.6f}"><ele>{el:.1f}</ele><time>{(start + timedelta(seconds=i * 20)).astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}</time></trkpt>'
                  for i, (la, lo, el) in enumerate(points))
    return ('<?xml version="1.0" encoding="UTF-8"?><gpx version="1.1" creator="healthposters demo" xmlns="http://www.topografix.com/GPX/1/1">'
            f"<trk><trkseg>{pts}</trkseg></trk></gpx>")


def _route(rnd, la, lo, km, climb, base_ele, n=240):
    """A wandering out-and-back or loop of about ``km`` kilometres."""
    pts, x, y = [], 0.0, 0.0
    heading = rnd.uniform(0, 2 * math.pi)
    step = km / n / 111.0
    loop = rnd.random() < 0.6
    for i in range(n):
        heading += rnd.gauss(0, 0.25) + (2 * math.pi / n if loop else 0)
        if not loop and i == n // 2:
            heading += math.pi
        x += math.cos(heading) * step; y += math.sin(heading) * step
        frac = i / (n - 1)
        el = base_ele + climb * math.sin(math.pi * frac) + rnd.gauss(0, 2)
        pts.append((la + y, lo + x / max(math.cos(math.radians(la)), 0.2), el))
    return pts


def make_demo(path: str, seed: int = 7) -> str:
    rnd = random.Random(seed)
    recs: list[str] = []
    workouts: list[str] = []
    routes: dict[str, str] = {}
    W, P = "Alex’s Apple Watch", "Alex’s iPhone"
    days = (END - START).days + 1
    prev_tz = HOME[0]
    jet = 0.0
    for i in range(days):
        d = START + timedelta(days=i)
        tzname, la, lo, where = _place(d)
        z = ZoneInfo(tzname)
        if tzname != prev_tz:
            a = datetime(d.year, d.month, d.day, 12, tzinfo=ZoneInfo(prev_tz)).utcoffset().total_seconds() / 3600
            b = datetime(d.year, d.month, d.day, 12, tzinfo=z).utcoffset().total_seconds() / 3600
            jet = max(-4, min(4, a - b)) * 0.8
            prev_tz = tzname
        jet *= 0.7
        weekend = d.weekday() >= 5
        travel = where != "home"
        t = i / days
        season = math.sin((d.timetuple().tm_yday - 100) / 365 * 2 * math.pi)
        running = d >= RUNNING_FROM
        injured = INJURY[0] <= d <= INJURY[1]
        fit = min(1.0, max(0.0, (d - RUNNING_FROM).days / 420)) if running else 0.0
        if injured:
            fit *= 0.75
        elif d > INJURY[1]:
            fit = max(fit * 0.8 + 0.2 * min(1, (d - INJURY[1]).days / 120), fit * 0.8)
        ldt = lambda h, m=0, dd=0: datetime(d.year, d.month, d.day, tzinfo=z) + timedelta(days=dd, hours=h, minutes=m)
        # --- steps, hour by hour
        base = 7200 + 1800 * season + 2500 * fit + (5500 if travel else 0) + (1500 if weekend else 0)
        if injured:
            base *= 0.55
        total = max(800, rnd.gauss(base, base * 0.28))
        if rnd.random() < 0.03:
            total *= 0.3      # a sick day
        prof = ([0, 0, 0, 0, 0, 0, 0.02, 0.06, 0.12, 0.05, 0.04, 0.05, 0.1, 0.06, 0.04, 0.04, 0.05, 0.09, 0.11, 0.06, 0.04, 0.02, 0.01, 0]
                if not weekend and not travel else
                [0, 0, 0, 0, 0, 0, 0, 0.01, 0.02, 0.05, 0.09, 0.11, 0.1, 0.1, 0.11, 0.11, 0.09, 0.08, 0.06, 0.04, 0.02, 0.01, 0, 0])
        for h, share in enumerate(prof):
            if share <= 0:
                continue
            v = total * share * rnd.uniform(0.7, 1.3)
            for src, k in ((W, 1.0), (P, rnd.uniform(0.6, 0.95))):
                recs.append(f'<Record type="HKQuantityTypeIdentifierStepCount" sourceName="{src}" unit="count" startDate="{_ts(ldt(h, 5))}" endDate="{_ts(ldt(h, 55))}" value="{v * k:.0f}"/>')
        dist = total * 0.00074 * (1.1 if running else 1.0)
        recs.append(f'<Record type="HKQuantityTypeIdentifierDistanceWalkingRunning" sourceName="{W}" unit="km" startDate="{_ts(ldt(12))}" endDate="{_ts(ldt(13))}" value="{dist:.2f}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierFlightsClimbed" sourceName="{P}" unit="count" startDate="{_ts(ldt(12))}" endDate="{_ts(ldt(13))}" value="{max(0, rnd.gauss(9 + (14 if travel else 0), 5)):.0f}"/>')
        kcal = 280 + total * 0.03 + rnd.gauss(0, 60)
        ex = max(2, rnd.gauss(14 + 30 * fit + (20 if travel else 0) - (12 if injured else 0), 12))
        recs.append(f'<Record type="HKQuantityTypeIdentifierActiveEnergyBurned" sourceName="{W}" unit="Cal" startDate="{_ts(ldt(12))}" endDate="{_ts(ldt(13))}" value="{kcal:.0f}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierAppleExerciseTime" sourceName="{W}" unit="min" startDate="{_ts(ldt(18))}" endDate="{_ts(ldt(19))}" value="{ex:.0f}"/>')
        # time in daylight: a few spells outdoors, only while the sun is up where Alex is
        for _ in range(rnd.randint(2, 6) + (3 if travel else 0)):
            t_a = ldt(0) + timedelta(minutes=rnd.uniform(6.5 * 60, 20 * 60))
            mins = rnd.uniform(3, 25)
            tm = t_a.timestamp() / 60
            if elevation(tm, la, lo) > 3 and elevation(tm + mins, la, lo) > 3:
                recs.append(f'<Record type="HKQuantityTypeIdentifierTimeInDaylight" sourceName="{W}" unit="min" startDate="{_ts(t_a)}" '
                            f'endDate="{_ts(t_a + timedelta(minutes=mins))}" value="{mins:.0f}"/>')
        stand = max(4, min(16, round(rnd.gauss(11 + (1 if travel else 0), 1.8))))
        for h in range(7, 23):   # stand hours start on the local hour
            v = "Stood" if rnd.random() < stand / 16 else "Idle"
            recs.append(f'<Record type="HKCategoryTypeIdentifierAppleStandHour" sourceName="{W}" startDate="{_ts(ldt(h))}" endDate="{_ts(ldt(h + 1))}" value="HKCategoryValueAppleStandHour{v}"/>')
        recs.append(f'<ActivitySummary dateComponents="{d.isoformat()}" activeEnergyBurned="{kcal:.1f}" activeEnergyBurnedGoal="{450 if d.year < 2024 else 550}" activeEnergyBurnedUnit="Cal" '
                    f'appleExerciseTime="{ex:.0f}" appleExerciseTimeGoal="30" appleStandHours="{stand}" appleStandHoursGoal="12"/>')
        # --- heart
        sleep_debt = 0.0
        rhr = 66 - 11 * fit + rnd.gauss(0, 1.8) + (3 if travel and jet else 0) + (2 if injured else 0)
        hrv = 34 + 20 * fit + rnd.gauss(0, 6) - abs(jet) * 3
        recs.append(f'<Record type="HKQuantityTypeIdentifierRestingHeartRate" sourceName="{W}" unit="count/min" startDate="{_ts(ldt(7))}" endDate="{_ts(ldt(7))}" value="{rhr:.0f}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierHeartRateVariabilitySDNN" sourceName="{W}" unit="ms" startDate="{_ts(ldt(3))}" endDate="{_ts(ldt(3))}" value="{max(12, hrv):.1f}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierWalkingHeartRateAverage" sourceName="{W}" unit="count/min" startDate="{_ts(ldt(15))}" endDate="{_ts(ldt(15))}" value="{rhr + 38 + rnd.gauss(0, 3):.0f}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierWalkingSpeed" sourceName="{P}" unit="km/hr" startDate="{_ts(ldt(12))}" endDate="{_ts(ldt(12))}" value="{4.7 + 0.35 * fit + rnd.gauss(0, 0.15):.2f}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierRespiratoryRate" sourceName="{W}" unit="count/min" startDate="{_ts(ldt(3))}" endDate="{_ts(ldt(3))}" value="{rnd.gauss(14.5, 0.6):.1f}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierOxygenSaturation" sourceName="{W}" unit="%" startDate="{_ts(ldt(3))}" endDate="{_ts(ldt(3))}" value="{min(1, rnd.gauss(0.965 - (0.03 if where == "Nepal" else 0), 0.01)):.3f}"/>')
        if i % 9 == 0 or (running and i % 5 == 0):
            vo2 = 36 + 8.5 * fit + rnd.gauss(0, 0.7)
            recs.append(f'<Record type="HKQuantityTypeIdentifierVO2Max" sourceName="{W}" unit="mL/min·kg" startDate="{_ts(ldt(18))}" endDate="{_ts(ldt(18))}" value="{vo2:.1f}"/>')
        if i % 7 == 0:
            recs.append(f'<Record type="HKQuantityTypeIdentifierBodyMass" sourceName="Scale" unit="kg" startDate="{_ts(ldt(7))}" endDate="{_ts(ldt(7))}" value="{78 - 4 * fit + 1.2 * math.cos(t * 12) + rnd.gauss(0, 0.4):.1f}"/>')
        for h in range(24):
            bpm = rhr + 4 + (0 if h < 6 or h > 22 else 18 + 10 * math.sin((h - 6) / 16 * math.pi)) + rnd.gauss(0, 4)
            recs.append(f'<Record type="HKQuantityTypeIdentifierHeartRate" sourceName="{W}" unit="count/min" startDate="{_ts(ldt(h, rnd.randint(0, 59)))}" endDate="{_ts(ldt(h, 59))}" value="{bpm:.0f}"/>')
        # --- workouts
        wk = []
        if running and not injured and d.weekday() in (1, 3, 6) and rnd.random() < 0.85:
            km = (5 + 4 * fit + (6 if d.weekday() == 6 else 0)) * rnd.uniform(0.8, 1.2)
            if d == date(2025, 4, 27):
                km = 21.1
            wk.append(("Running", ldt(6, 40) if d.weekday() < 5 else ldt(8, 30), km / (9.5 + 2 * fit) * 60, km, rnd.uniform(15, 60), 20))
        if d.weekday() in (0, 4) and rnd.random() < 0.7:
            wk.append(("TraditionalStrengthTraining", ldt(18, 30), rnd.uniform(35, 60), None, 0, 0))
        if d.weekday() == 2 and rnd.random() < 0.5:
            wk.append(("Yoga", ldt(19, 30), rnd.uniform(30, 60), None, 0, 0))
        if weekend and not travel and 5 <= d.month <= 9 and rnd.random() < 0.35:
            km = rnd.uniform(20, 55)
            wk.append(("Cycling", ldt(9), km / 22 * 60, km, rnd.uniform(80, 400), 10))
        if travel and where in ("Dolomites", "Nepal", "Switzerland", "Japan", "Portugal", "Mexico") and rnd.random() < 0.6:
            km = rnd.uniform(6, 18)
            climb = {"Dolomites": 900, "Nepal": 1100, "Switzerland": 1200}.get(where, 350) * rnd.uniform(0.6, 1.2)
            base_ele = {"Dolomites": 1800, "Nepal": 2600, "Switzerland": 1700, "Mexico": 2300}.get(where, 100)
            wk.append(("Hiking", ldt(8, 30), km / 3.5 * 60 + climb / 6, km, climb, base_ele))
        if d.weekday() == 5 and not travel and rnd.random() < 0.15:
            wk.append(("Tennis", ldt(10), rnd.uniform(50, 90), None, 0, 0))
        for kind, st, mins, km, climb, base_ele in wk:
            st += timedelta(minutes=rnd.gauss(0, 35))
            en = st + timedelta(minutes=mins)
            hr = {"Running": 152, "Cycling": 138, "Hiking": 122, "TraditionalStrengthTraining": 112, "Yoga": 92, "Tennis": 135}[kind] - 8 * fit
            stats = (f'<WorkoutStatistics type="HKQuantityTypeIdentifierActiveEnergyBurned" startDate="{_ts(st)}" endDate="{_ts(en)}" sum="{mins * hr / 18:.0f}" unit="Cal"/>'
                     f'<WorkoutStatistics type="HKQuantityTypeIdentifierHeartRate" startDate="{_ts(st)}" endDate="{_ts(en)}" average="{hr + rnd.gauss(0, 4):.0f}" minimum="80" maximum="{hr + 25:.0f}" unit="count/min"/>')
            if km:
                dtype = "DistanceCycling" if kind == "Cycling" else "DistanceWalkingRunning"
                stats += f'<WorkoutStatistics type="HKQuantityTypeIdentifier{dtype}" startDate="{_ts(st)}" endDate="{_ts(en)}" sum="{km:.2f}" unit="km"/>'
            route = ""
            if km and (kind != "Running" or rnd.random() < 0.35):
                name = f"route_{fmt_when(st, '%Y-%m-%d_%-I.%M%p')}.gpx"
                routes[name] = _gpx(_route(rnd, la, lo, km, climb, base_ele + 10), st)
                route = (f'<WorkoutRoute sourceName="{W}" startDate="{_ts(st)}" endDate="{_ts(en)}"><FileReference path="/workout-routes/{name}"/></WorkoutRoute>')
            workouts.append(f'<Workout workoutActivityType="HKWorkoutActivityType{kind}" duration="{mins:.1f}" durationUnit="min" sourceName="{W}" startDate="{_ts(st)}" endDate="{_ts(en)}">'
                            f'<MetadataEntry key="HKTimeZone" value="{tzname}"/>{stats}{route}</Workout>')
        # --- sleep (the night that starts this evening)
        if rnd.random() < 0.08:
            continue   # watch charging
        friday_sat = d.weekday() in (4, 5)
        bed = 23.2 + (0.9 if friday_sat else 0) + rnd.gauss(0, 0.45) + jet + (0.4 if travel else 0)
        dur = max(4.5, rnd.gauss(7.1 + (0.6 if friday_sat else 0) - (0.5 if d.weekday() == 6 else 0) + 0.2 * fit - abs(jet) * 0.4, 0.65))
        t0 = ldt(0) + timedelta(hours=bed)
        tcur, end = t0, t0 + timedelta(hours=dur)
        cyc = 0
        while tcur < end:
            cyc += 1
            deep = max(0, rnd.gauss(0.55 if cyc <= 2 else 0.12, 0.12))
            rem = max(0.05, rnd.gauss(0.15 + 0.07 * cyc, 0.05))
            core = max(0.2, rnd.gauss(0.75, 0.15))
            for stg, hrs in (("Core", core * 0.4), ("Deep", deep), ("Core", core * 0.6), ("REM", rem)):
                if hrs <= 0.02 or tcur >= end:
                    continue
                t1 = min(end, tcur + timedelta(hours=hrs))
                recs.append(f'<Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="{W}" startDate="{_ts(tcur)}" endDate="{_ts(t1)}" value="HKCategoryValueSleepAnalysisAsleep{stg}">'
                            f'<MetadataEntry key="HKTimeZone" value="{tzname}"/></Record>')
                tcur = t1
            if rnd.random() < 0.35 and tcur < end:
                t1 = tcur + timedelta(minutes=rnd.uniform(2, 12))
                recs.append(f'<Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="{W}" startDate="{_ts(tcur)}" endDate="{_ts(t1)}" value="HKCategoryValueSleepAnalysisAwake">'
                            f'<MetadataEntry key="HKTimeZone" value="{tzname}"/></Record>')
                tcur = t1
        recs.append(f'<Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="{P}" startDate="{_ts(t0 - timedelta(minutes=20))}" endDate="{_ts(end + timedelta(minutes=10))}" value="HKCategoryValueSleepAnalysisInBed">'
                    f'<MetadataEntry key="HKTimeZone" value="{tzname}"/></Record>')
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE HealthData [\n<!ELEMENT HealthData (ExportDate,Me,(Record|Workout|ActivitySummary)*)>\n]>\n'
           f'<HealthData locale="en_US"><ExportDate value="{END.isoformat()} 21:00:00 -0500"/>'
           '<Me HKCharacteristicTypeIdentifierDateOfBirth="1991-03-14" HKCharacteristicTypeIdentifierBiologicalSex="HKBiologicalSexNotSet"/>\n'
           + "\n".join(recs) + "\n" + "\n".join(workouts) + "\n</HealthData>\n")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("apple_health_export/export.xml", xml)
        for n, gpx in routes.items():
            zf.writestr(f"apple_health_export/workout-routes/{n}", gpx)
    return path
