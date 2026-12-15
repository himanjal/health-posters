"""Build small synthetic exports for tests (no real personal data)."""
from __future__ import annotations

import json
import math
import random
import zipfile
from datetime import date, datetime, timedelta, timezone


def _gpx(lat0, lon0, start: datetime, n=200):
    pts = []
    for i in range(n):
        a = i / n * 2 * math.pi
        lat = lat0 + 0.01 * math.sin(a) + 0.002 * math.sin(5 * a)
        lon = lon0 + 0.015 * math.cos(a)
        ele = 1200 + 400 * math.sin(a / 2)
        t = (start + timedelta(seconds=30 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        pts.append(f'<trkpt lat="{lat:.6f}" lon="{lon:.6f}"><ele>{ele:.1f}</ele><time>{t}</time></trkpt>')
    return ('<?xml version="1.0" encoding="UTF-8"?><gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1">'
            f'<trk><trkseg>{"".join(pts)}</trkseg></trk></gpx>')


def apple_zip(path, days=500, seed=1):
    rnd = random.Random(seed)
    start = date(2024, 1, 1)
    recs, routes = [], {}
    tzs = [("America/New_York", -5), ("Europe/Rome", 1), ("Asia/Kolkata", 5.5)]
    for i in range(days):
        d = start + timedelta(days=i)
        ds = d.isoformat()
        for src in ("Test’s Apple Watch", "Test’s iPhone"):
            steps = rnd.randint(2000, 15000)
            parts = (0.2, 0.5, 0.3) if d.weekday() < 5 else (0.05, 0.35, 0.6)
            for hh, share in zip((8, 12, 18), parts):
                recs.append(f'<Record type="HKQuantityTypeIdentifierStepCount" sourceName="{src}" unit="count" startDate="{ds} {hh:02d}:00:00 -0500" endDate="{ds} {hh:02d}:10:00 -0500" value="{steps * share:.0f}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierDistanceWalkingRunning" sourceName="w" unit="mi" startDate="{ds} 12:00:00 -0500" endDate="{ds} 12:10:00 -0500" value="{rnd.uniform(1, 6):.2f}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierRestingHeartRate" sourceName="w" unit="count/min" startDate="{ds} 08:00:00 -0500" endDate="{ds} 08:00:00 -0500" value="{60 + rnd.randint(-5, 5) - i/100:.0f}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierHeartRateVariabilitySDNN" sourceName="w" unit="ms" startDate="{ds} 08:00:00 -0500" endDate="{ds} 08:00:00 -0500" value="{45 + rnd.randint(-8, 8)}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierAppleExerciseTime" sourceName="w" unit="min" startDate="{ds} 18:00:00 -0500" endDate="{ds} 18:30:00 -0500" value="{rnd.randint(5, 60)}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierWalkingSpeed" sourceName="w" unit="mi/hr" startDate="{ds} 12:00:00 -0500" endDate="{ds} 12:00:00 -0500" value="{2.9 + i/2000 + rnd.uniform(-0.2, 0.2):.2f}"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierOxygenSaturation" sourceName="w" unit="%" startDate="{ds} 03:00:00 -0500" endDate="{ds} 03:00:00 -0500" value="{rnd.uniform(0.94, 0.99):.2f}"/>')
        recs.append(f'<ActivitySummary dateComponents="{ds}" activeEnergyBurned="{rnd.uniform(200, 800):.1f}" activeEnergyBurnedGoal="500" activeEnergyBurnedUnit="Cal" '
                    f'appleExerciseTime="{rnd.randint(5, 60)}" appleExerciseTimeGoal="30" appleStandHours="{rnd.randint(6, 14)}" appleStandHoursGoal="12"/>')
        recs.append(f'<Record type="HKQuantityTypeIdentifierFlightsClimbed" sourceName="w" unit="count" startDate="{ds} 12:00:00 -0500" endDate="{ds} 12:10:00 -0500" value="{rnd.randint(0, 15)}"/>')
        if i % 20 == 0:
            recs.append(f'<Record type="HKQuantityTypeIdentifierVO2Max" sourceName="w" unit="mL/min·kg" startDate="{ds} 08:00:00 -0500" endDate="{ds} 08:00:00 -0500" value="{33 + rnd.uniform(-2, 2):.1f}"/>')
        for hh in range(0, 24, 2):
            recs.append(f'<Record type="HKQuantityTypeIdentifierHeartRate" sourceName="w" unit="count/min" startDate="{ds} {hh:02d}:10:00 -0500" endDate="{ds} {hh:02d}:10:00 -0500" value="{60 + 25*math.sin((hh-4)/24*2*math.pi) + rnd.uniform(-5,5):.0f}"/>')
        tz, off = tzs[(i // 60) % 3]
        o = f"{'+' if off >= 0 else '-'}{int(abs(off)):02d}{int(round(abs(off) % 1 * 60)):02d}"
        if 100 <= i < 114:  # a trip logged only as time in bed (iPhone Bedtime), in another time zone
            recs.append(f'<Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="Test’s iPhone" startDate="{ds} 23:00:00 -0500" endDate="{(d + timedelta(days=1)).isoformat()} 07:00:00 -0500" value="HKCategoryValueSleepAnalysisInBed">'
                        f'<MetadataEntry key="HKTimeZone" value="America/Chicago"/></Record>')
        elif i % 3 != 2 and i >= 200:  # newer watches record sleep stages
            n1 = (d + timedelta(days=1)).isoformat()
            segs = [(ds, "23:30", n1, "01:00", "Core"), (n1, "01:00", n1, "02:00", "Deep"), (n1, "02:00", n1, "03:30", "Core"),
                    (n1, "03:30", n1, "04:30", "REM"), (n1, "04:30", n1, "06:30", "Core"), (n1, "06:30", n1, "06:40", "Awake")]
            for a, ta, b, tb, stg in segs:
                kind = "Awake" if stg == "Awake" else f"Asleep{stg}"
                recs.append(f'<Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="w" startDate="{a} {ta}:00 {o}" endDate="{b} {tb}:00 {o}" value="HKCategoryValueSleepAnalysis{kind}">'
                            f'<MetadataEntry key="HKTimeZone" value="{tz}"/></Record>')
        elif i % 3 != 2:  # some nights missing (watch charging)
            recs.append(f'<Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="w" startDate="{ds} 23:30:00 {o}" endDate="{(d + timedelta(days=1)).isoformat()} 06:30:00 {o}" value="HKCategoryValueSleepAnalysisAsleepCore">'
                        f'<MetadataEntry key="HKTimeZone" value="{tz}"/></Record>')
    workouts = []
    spots = [(40.7, -74.0), (39.95, -75.16), (42.36, -71.06), (38.9, -77.03), (41.5, -81.7),   # US
             (45.46, 9.19), (41.9, 12.5), (43.77, 11.25)]                                     # Italy
    for k in range(8):
        d = start + timedelta(days=15 + k * 40)
        name = f"route_{d.isoformat()}_9.00am.gpx"
        routes[name] = _gpx(*spots[k], datetime(d.year, d.month, d.day, 14))
        workouts.append(f'<Workout workoutActivityType="HKWorkoutActivityTypeHiking" duration="120" startDate="{d.isoformat()} 09:00:00 -0500" endDate="{d.isoformat()} 11:00:00 -0500">'
                        f'<WorkoutRoute sourceName="w" startDate="{d.isoformat()} 09:00:00 -0500" endDate="{d.isoformat()} 11:00:00 -0500"><FileReference path="/workout-routes/{name}"/></WorkoutRoute></Workout>')
    for k in range(0, days, 4):  # strength and runs without GPS, with workout statistics
        d = start + timedelta(days=k)
        kind, mins = (("HKWorkoutActivityTypeTraditionalStrengthTraining", 45) if k % 8 == 0 else ("HKWorkoutActivityTypeRunning", 30))
        workouts.append(f'<Workout workoutActivityType="{kind}" duration="{mins}" durationUnit="min" startDate="{d.isoformat()} 07:00:00 -0500" endDate="{d.isoformat()} 07:{mins:02d}:00 -0500">'
                        f'<WorkoutStatistics type="HKQuantityTypeIdentifierActiveEnergyBurned" startDate="{d.isoformat()} 07:00:00 -0500" endDate="{d.isoformat()} 07:30:00 -0500" sum="{mins * 9}" unit="Cal"/>'
                        f'<WorkoutStatistics type="HKQuantityTypeIdentifierHeartRate" startDate="{d.isoformat()} 07:00:00 -0500" endDate="{d.isoformat()} 07:30:00 -0500" average="{140 - k/20:.0f}" minimum="90" maximum="170" unit="count/min"/>'
                        + (f'<WorkoutStatistics type="HKQuantityTypeIdentifierDistanceWalkingRunning" startDate="{d.isoformat()} 07:00:00 -0500" endDate="{d.isoformat()} 07:30:00 -0500" sum="3.1" unit="mi"/>' if "Running" in kind else "")
                        + '</Workout>')
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE HealthData [\n<!ELEMENT HealthData (ExportDate,Me,(Record|Workout)*)>\n]>\n'
           '<HealthData locale="en_US"><ExportDate value="2025-06-01 10:00:00 -0500"/><Me HKCharacteristicTypeIdentifierDateOfBirth="1990-05-04" HKCharacteristicTypeIdentifierBiologicalSex="HKBiologicalSexNotSet"/>'
           + "\n".join(recs) + "\n".join(workouts) + "</HealthData>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("apple_health_export/export.xml", xml)
        for n, g in routes.items():
            z.writestr(f"apple_health_export/workout-routes/{n}", g)
    return path


def garmin_zip(path, days=420, seed=2):
    rnd = random.Random(seed)
    start = date(2024, 3, 1)
    uds, sleep, acts, vo2 = [], [], [], []
    for i in range(days):
        d = start + timedelta(days=i)
        off = (-7, 1, 5.75)[(i // 120) % 3]
        t0 = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        uds.append({"calendarDate": d.isoformat(), "wellnessStartTimeLocal": int(t0.timestamp() * 1000),
                    "wellnessStartTimeGmt": int((t0 - timedelta(hours=off)).timestamp() * 1000), "totalSteps": rnd.randint(3000, 18000), "totalDistanceMeters": rnd.randint(2000, 12000),
                    "floorsAscendedInMeters": rnd.uniform(0, 40), "restingHeartRate": 55 + rnd.randint(-4, 4), "activeKilocalories": rnd.randint(200, 900)})
        st = datetime(d.year, d.month, d.day, 23, 15)
        sleep.append({"calendarDate": (d + timedelta(days=1)).isoformat(), "sleepStartTimestampGMT": int(st.timestamp() * 1000),
                      "sleepEndTimestampGMT": int((st + timedelta(hours=7)).timestamp() * 1000),
                      "deepSleepSeconds": 5000, "lightSleepSeconds": 14000, "remSleepSeconds": 5000})
        if i % 30 == 0:
            vo2.append({"calendarDate": d.isoformat(), "vo2MaxValue": 45 + rnd.uniform(-2, 2)})
        if i % 9 == 0:
            lat, lon = ((47.6, -122.3), (46.5, 11.3), (27.7, 85.3))[(i // 120) % 3]
            acts.append({"activityType": "hiking", "name": "Hike", "startTimeLocal": int(datetime(d.year, d.month, d.day, 9).timestamp() * 1000),
                         "distance": rnd.randint(500000, 2000000), "duration": rnd.randint(60, 300) * 60000, "calories": rnd.randint(200, 900), "avgHr": rnd.randint(100, 140), "elevationGain": rnd.randint(20000, 120000),
                         "startLatitude": lat, "startLongitude": lon})
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("DI_CONNECT/DI-Connect-Wellness/2024-03-01_2025-04-25_123_UDSFile.json", json.dumps(uds))
        z.writestr("DI_CONNECT/DI-Connect-Wellness/2024-03-01_2025-04-25_sleepData.json", json.dumps(sleep))
        z.writestr("DI_CONNECT/DI-Connect-Metrics/MetricsMaxMetData_20240301_20250425_123.json", json.dumps(vo2))
        z.writestr("DI_CONNECT/DI-Connect-Fitness/test_0_summarizedActivities.json", json.dumps([{"summarizedActivitiesExport": acts}]))
    return path


def timeline_json(path):
    """Google Maps phone export covering a trip the health export missed."""
    segs = []
    for i in range(14):
        d = date(2024, 4, 10 + i)
        segs.append({"startTime": f"{d.isoformat()}T09:00:00.000+09:00", "endTime": f"{d.isoformat()}T18:00:00.000+09:00",
                     "startTimeTimezoneUtcOffsetMinutes": 540,
                     "visit": {"topCandidate": {"placeLocation": {"latLng": "35.68°, 139.69°"}}}})
    with open(path, "w") as fh:
        json.dump({"semanticSegments": segs}, fh)
    return path


def takeout_semantic(path):
    obj = {"timelineObjects": [{"placeVisit": {"location": {"latitudeE7": 356800000, "longitudeE7": 1396900000},
                                                "duration": {"startTimestamp": "2024-04-12T00:00:00Z"}}}]}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Takeout/Location History/Semantic Location History/2024/2024_APRIL.json", json.dumps(obj))
    return path
