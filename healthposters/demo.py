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


def _gpx(points, start) -> str:
    """``start`` is the first point's time (points then 20 s apart), or a list of every point's time."""
    times = start if isinstance(start, list) else [start + timedelta(seconds=i * 20) for i in range(len(points))]
    pts = "".join(f'<trkpt lat="{la:.6f}" lon="{lo:.6f}"><ele>{el:.1f}</ele><time>{tm.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}</time></trkpt>'
                  for (la, lo, el), tm in zip(points, times))
    return ('<?xml version="1.0" encoding="UTF-8"?><gpx version="1.1" creator="healthposters demo" xmlns="http://www.topografix.com/GPX/1/1">'
            f"<trk><trkseg>{pts}</trkseg></trk></gpx>")


def _walk_times(rnd, points, st, fit):
    """Each point's time when walked at a hiker's pace on each slope (slower in thin air), with a few breaks."""
    times, t = [st], st
    for (la0, lo0, e0), (la1, lo1, e1) in zip(points, points[1:]):
        km = math.hypot((la1 - la0) * 110.57, (lo1 - lo0) * 111.32 * math.cos(math.radians(la0)))
        v = 6 * math.exp(-3.5 * abs((e1 - e0) / max(km * 1000, 1) + .05)) * (.8 + .25 * fit) * rnd.uniform(.9, 1.1)
        if e1 > 3000:
            v *= 1 - (e1 - 3000) / 8000
        t += timedelta(seconds=km / max(v, .3) * 3600 + (rnd.uniform(300, 900) if rnd.random() < .01 else 0))
        times.append(t)
    return times


def _hike_hr(points, times, fit, rnd):
    """A heart-rate sample about every minute: higher on the way up, and at altitude."""
    out, last = [], None
    for k in range(1, len(points)):
        if last and (times[k] - last).total_seconds() < 60:
            continue
        dt = max((times[k] - times[k - 1]).total_seconds(), 1)
        climb = max(0.0, points[k][2] - points[k - 1][2]) / dt * 3600
        out.append((times[k], 100 + climb * .06 - 10 * fit + max(0.0, points[k][2] - 2800) * .006 + rnd.gauss(0, 4)))
        last = times[k]
    return out


def _home_loop(la, lo):
    """The same loop in the hills near home, walked again and again."""
    r = random.Random(777)
    return _route(r, la + .35, lo - .05, 11, 420, 60, n=320)


def _trek(la, lo):
    """Five days through the hills, one continuous route: up to a high pass on day 4, then down."""
    r = random.Random(4242)
    pts, x, y, heading, n = [], 0.0, 0.0, .6, 5 * 260
    for i in range(n):
        # Wander about a course that bends slowly, so the path winds but keeps going somewhere.
        course = .6 + .9 * math.sin(i / 400)
        heading += r.gauss(0, .22) + .06 * (course - heading)
        x += math.cos(heading) * .00028; y += math.sin(heading) * .00028
        f = i / (n - 1)
        el = 2600 + 1950 * math.sin(math.pi * min(1, f / .78) / 2) ** 1.4 * (1 if f < .78 else 1 - (f - .78) / .22 * .55)
        el += 70 * math.sin(i / 31) + 35 * math.sin(i / 11) + r.gauss(0, 2)   # ups and downs along the way
        pts.append((la + y, lo + x / math.cos(math.radians(la)), el))
    return [pts[k * 260:(k + 1) * 260 + 1] for k in range(5)]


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
    loop = _home_loop(HOME[1], HOME[2])
    trek = dict(zip([date(2024, 1, 8) + timedelta(days=k) for k in range(5)], _trek(28.05, 84.85)))
    for k in (3, 4):                  # a jeep ride before day 4: the walk goes on 13 km away, lower down
        dd = date(2024, 1, 8) + timedelta(days=k)
        trek[dd] = [(la + .04, lo + .12, e - 250) for la, lo, e in trek[dd]]
    hike_n = 0
    trnd = random.Random(seed + 1)   # the timed hikes draw from their own stream, leaving the rest as it was
    wrnd = random.Random(seed + 2)   # walking measures (gait, stairs) too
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
        # the iPhone's walking measures: stride and balance get better as Alex gets fitter, worse while injured
        hurt = 1.0 if injured else 0.0
        for h in (9, 13, 18):
            st = ldt(h, wrnd.randint(0, 50))
            recs.append(f'<Record type="HKQuantityTypeIdentifierWalkingStepLength" sourceName="{P}" unit="in" startDate="{_ts(st)}" endDate="{_ts(st)}" value="{26.2 + 1.4 * fit - 1.6 * hurt + wrnd.gauss(0, 0.8):.1f}"/>')
            recs.append(f'<Record type="HKQuantityTypeIdentifierWalkingDoubleSupportPercentage" sourceName="{P}" unit="%" startDate="{_ts(st)}" endDate="{_ts(st)}" value="{0.315 - 0.012 * fit + 0.025 * hurt + wrnd.gauss(0, 0.012):.3f}"/>')
            asym = max(0.0, wrnd.gauss(0.06 + 0.12 * hurt, 0.05)) if wrnd.random() < 0.25 + 0.5 * hurt else 0.0
            recs.append(f'<Record type="HKQuantityTypeIdentifierWalkingAsymmetryPercentage" sourceName="{P}" unit="%" startDate="{_ts(st)}" endDate="{_ts(st)}" value="{asym:.3f}"/>')
        if wrnd.random() < 0.3:
            for typ, base in (("StairAscentSpeed", 1.0), ("StairDescentSpeed", 1.05)):
                recs.append(f'<Record type="HKQuantityTypeIdentifier{typ}" sourceName="{P}" unit="ft/s" startDate="{_ts(ldt(8))}" endDate="{_ts(ldt(8))}" value="{base + 0.12 * fit - 0.15 * hurt + wrnd.gauss(0, 0.08):.2f}"/>')
        if d.weekday() == 0:
            recs.append(f'<Record type="HKQuantityTypeIdentifierAppleWalkingSteadiness" sourceName="{P}" unit="%" startDate="{_ts(ldt(0))}" endDate="{_ts(ldt(0))}" value="{min(1, 0.86 + 0.06 * fit - 0.12 * hurt + wrnd.gauss(0, 0.015)):.3f}"/>')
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
        if travel and where in ("Dolomites", "Nepal", "Switzerland", "Japan", "Portugal", "Mexico") and rnd.random() < 0.6 and not date(2024, 1, 7) <= d <= date(2024, 1, 13):
            km = rnd.uniform(6, 18)
            climb = {"Dolomites": 900, "Nepal": 1100, "Switzerland": 1200}.get(where, 350) * rnd.uniform(0.6, 1.2)
            base_ele = {"Dolomites": 1800, "Nepal": 2600, "Switzerland": 1700, "Mexico": 2300}.get(where, 100)
            wk.append(("Hiking", ldt(8, 30), km / 3.5 * 60 + climb / 6, km, climb, base_ele))
        if d.weekday() == 5 and not travel and rnd.random() < 0.15:
            wk.append(("Tennis", ldt(10), rnd.uniform(50, 90), None, 0, 0))
        timed = []                        # recordings: ([(points, start or None), ...], minutes after the last)
        if d == date(2024, 1, 8):         # days 1 and 2 in one recording, paused for the night
            timed.append(([(trek[d], ldt(7, 20)), (trek[d + timedelta(days=1)], ldt(7, 20, dd=1))], 0))
        elif d == date(2024, 1, 10):      # an accidental stop: two recordings for one day
            leg = trek[d]; c = len(leg) * 45 // 100
            timed += [([(leg[:c + 1], ldt(7, 10))], 0), ([(leg[c + 1:], None)], 8)]
        elif d in trek and d != date(2024, 1, 9):
            timed.append(([(trek[d], ldt(7, 20))], 0))
        elif not travel and weekend and 4 <= d.month <= 10 and d.toordinal() % 35 in (0, 1, 2, 3, 4, 5, 6) and d.weekday() == 6:
            timed.append(([(loop, ldt(8, 45))], 0))
        prev_end = None
        for parts, wait in timed:
            pts, times = [], []
            for part, st0 in parts:
                times += _walk_times(trnd, part, st0 or prev_end + timedelta(minutes=wait), fit)
                pts += part
            if parts[0][0] is loop and trnd.random() < .3:
                # paused at the top; on resuming, the altitude reads 0 for a while
                k = max(range(len(pts)), key=lambda j: pts[j][2])
                times = times[:k + 1] + [t + timedelta(minutes=20) for t in times[k + 1:]]
                pts = pts[:k + 1] + [(la, lo, 0.0) for la, lo, _ in pts[k + 1:k + 26]] + pts[k + 26:]
            if d == date(2024, 1, 12):        # paused for half a kilometre on the last day: no points there
                pts, times = pts[:100] + pts[117:], times[:100] + times[117:]
            st = times[0]
            prev_end = times[-1]
            km = sum(math.hypot((b[0] - a[0]) * 110.57, (b[1] - a[1]) * 111.32 * math.cos(math.radians(a[0]))) for a, b in zip(pts, pts[1:]))
            hr = _hike_hr(pts, times, fit, trnd)
            for tm, v in hr:
                recs.append(f'<Record type="HKQuantityTypeIdentifierHeartRate" sourceName="{W}" unit="count/min" startDate="{_ts(tm)}" endDate="{_ts(tm)}" value="{v:.0f}"/>')
            hike_n += 1
            name = f"route_{fmt_when(st, '%Y-%m-%d_%-I.%M%p')}_{hike_n}.gpx"
            routes[name] = _gpx(pts, times)
            en, avg = times[-1], sum(v for _, v in hr) / max(len(hr), 1)
            stats = (f'<WorkoutStatistics type="HKQuantityTypeIdentifierDistanceWalkingRunning" startDate="{_ts(st)}" endDate="{_ts(en)}" sum="{km:.2f}" unit="km"/>'
                     f'<WorkoutStatistics type="HKQuantityTypeIdentifierHeartRate" startDate="{_ts(st)}" endDate="{_ts(en)}" average="{avg:.0f}" minimum="85" maximum="{avg + 25:.0f}" unit="count/min"/>')
            workouts.append(f'<Workout workoutActivityType="HKWorkoutActivityTypeHiking" duration="{(en - st).total_seconds() / 60:.1f}" durationUnit="min" sourceName="{W}" startDate="{_ts(st)}" endDate="{_ts(en)}">'
                            f'<MetadataEntry key="HKTimeZone" value="{tzname}"/>{stats}<WorkoutRoute sourceName="{W}" startDate="{_ts(st)}" endDate="{_ts(en)}"><FileReference path="/workout-routes/{name}"/></WorkoutRoute></Workout>')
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
