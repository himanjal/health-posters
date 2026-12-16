# Health posters

Turn an **Apple Health** or **Garmin Connect** export into an interactive dashboard
of art-style infographics, and print-ready posters (18×24 in, PDF and PNG up to 300 DPI).
It runs as a small web app on your own computer: drop in your export, explore it, filter
it, dive into any day, and download the posters. Nothing is uploaded anywhere.

![The explore dashboard](docs/explore-dashboard.png)

| The fitness line | A thousand nights | The week, hour by hour |
|---|---|---|
| ![](docs/example-fitness-line.png) | ![](docs/example-thousand-nights.png) | ![](docs/example-week-clock.png) |

| Tree rings | Inside the night | Every workout |
|---|---|---|
| ![](docs/example-tree-rings.png) | ![](docs/example-inside-the-night.png) | ![](docs/example-every-workout.png) |

| What moves together | Personal bests | Calendar |
|---|---|---|
| ![](docs/example-what-moves-together.png) | ![](docs/example-personal-bests.png) | ![](docs/example-calendar.png) |

| Year wrapped | Steps by country |
|---|---|
| ![](docs/example-wrapped-2024.png) | ![](docs/example-steps-by-country.png) |

*(Examples drawn from the built-in sample data: a fictional person, not a real export.)*

No export to hand? `healthposters demo` (or **Try it with sample data** in the app) makes a realistic
four-year sample with travel, a running habit, an injury and a half marathon.

## The posters

| Poster | What it shows | Needs |
|---|---|---|
| **Steps by country** | Bubble chart, area = total steps per country, plus a table of every country | Locations in 2+ countries |
| **A day in each country** | Every day as a dot, grouped by country, sorted by the typical day | Locations in 2+ countries |
| **Every day, every step** | Every day as one bar (height = steps, colour = where you were), one row per year, with your moments and your biggest day labelled | 60+ days of steps |
| **The journey, one arc at a time** | Every move between places drawn as arcs, plus every stay listed by year | 3+ places |
| **How I slept, where** | Typical bedtime to waking in each country, shaded by how often you were asleep at each hour | Sleep in 2+ countries |
| **Inside the night** | The tide of sleep stages through a typical night, and the deep/core/REM mix month by month | 20+ nights with stages |
| **Every workout** | Every workout as a star: day of the year × time of day, sized by duration or energy, coloured by kind | 10+ workouts |
| **The fitness line** | One 0–100 fitness score over time (see below), with your moments marked and a braid of the measures behind it. Settings: smoothing window, the weight of each measure | 2+ fitness measures, 60+ scored days |
| **How I walk** | Walking speed day by day against the range common for healthy adults, with your fastest and slowest months; cards for step length, double support, steadiness, uneven steps, stair speed and walking heart rate at your usual pace, each with its change since your first year; and every day's walking speed as a calendar strip | 60+ days of iPhone walking speed (Apple Health) |
| **The shape of my day** | A 24-hour radial clock of typical heart rate at each time of day, one loop per chapter/year | Intraday heart rate (Apple Watch) |
| **A thousand nights** | Every night as one line from falling asleep to waking, a column per year. Colour by length, sleep stages, weekday or place | 30+ nights |
| **Light paintings** | Every GPS route traced as a glowing line on black (hikes if you have 12+, otherwise all activities) | 4+ GPS activities |
| **The week, hour by hour** | A radial clock of the whole week: steps (or heart rate) for every hour, Monday to Sunday, with the busiest hour, weekday vs weekend | Hourly steps or heart rate on 28+ days |
| **Tree rings** | A ring per year, a sliver per day, coloured by any measure you pick | 60+ days of any measure |
| **The resting heartbeat** | Resting heart rate as a seismograph, one row per year | 60+ days of resting HR |
| **Every day, one square** | Calendar of every day shaded by steps; GPS-activity days outlined | 60+ days of steps |
| **Closing the rings** | Every day's move/exercise/stand rings as tiny glyphs, and how often each closed per month | Apple Watch rings on 30+ days |
| **Personal bests** | Records and streaks: biggest day, longest streak, calmest heart, longest night, most workouts in a week, highest point, biggest climb and more | 4+ records |
| **What moves together** | A matrix of which measures rise and fall together, plus a close look at any pair (raw, or vs your own normal; with a lag of 0–2 days) | 3+ measures with 30+ days |
| **Chapters / years side by side** | Medians of steps, resting HR, HRV, sleep, walking speed, VO2 max, flights and distance across periods you choose (default: your last three years) | Two periods with data |
| **Year wrapped** | One page per year: steps, biggest day, climbing, highest point, countries, distance, calmest month, typical night (each against the year before, over the same dates while a year is still going), and the year as a bar strip | A year with 120+ days of steps |

Posters appear in this order. A poster whose data is missing is skipped, and the app tells you why.

## Install

Python 3.10+.

```bash
git clone https://github.com/himanjal/health-posters.git
cd health-posters
python3 -m venv .venv && source .venv/bin/activate   # macOS/Linux; on Windows: .venv\Scripts\activate
python -m pip install -e ".[all]"     # web app + PDF/PNG + Garmin GPS
python -m playwright install chromium # one-time browser download for PDF/PNG
```

In a new terminal, run `source .venv/bin/activate` again before using `healthposters`.

The minimal install (`python -m pip install -e .`) previews posters as HTML. The extras are:

| Extra | Adds |
|---|---|
| `render` | PDF and PNG output (Playwright + Chromium) |
| `garmin` | GPS tracks from Garmin `.fit` files (`fitparse`) |

For the nicest type, install the free **DM Sans** font; otherwise a system sans-serif is used.

## Use it

### Web app

```bash
healthposters serve              # opens http://127.0.0.1:8765
```

1. Export your data:
   - **Apple:** iPhone → Health → your picture → *Export All Health Data*. AirDrop or save the `export.zip`.
   - **Garmin:** account.garmin.com → *Data Management* → *Export Your Data*. Garmin emails a zip link.
2. Drop the export onto the page: the zip, the unzipped folder, or several files at once (or click to choose).
3. Optionally, your name for the posters, then **Make my posters** (or **try it with sample data**). A bar fills as the export is read.
4. Your **home country** (fills days with no recorded location) is guessed as the country with the most days in your data, and units
   follow it (miles in the US and UK, kilometres elsewhere); the results page says what it guessed. Change them there, and add
   **trips** by hand (`2018-12-27, 2019-01-14, IN`), **chapters** to compare (`Old job, 2021-01-01, 2024-02-29`), and **moments** to label on timelines (`2024-01-15, Left my job`).
5. Preview, change options and redraw (no re-reading), then download single posters or everything as a zip.

Exports and posters are kept in `~/.healthposters/jobs` (change with `HEALTHPOSTERS_HOME`) until you delete them on the page.

### Explore dashboard

Each export gets a dashboard (**Open the dashboard →** on the results page, or `/jobs/<id>/explore`):

- **Views** on the left, grouped (Fitness, Movement, Sleep, Heart, Workouts, Places, Overview, Explore).
- **Filters** on the right apply to every view: a date range (with quick chips per year and a brush over the
  whole history), weekdays / weekends, and countries. The fitness score keeps your whole history as its
  baseline, so a filtered score still means the same thing.
- **Settings** for the current view (metric, colouring, smoothing, weights, the pair to compare, …) are
  generated from each poster's parameters.
- **Hover** anything for exact values. **Click** to dive deeper: a year or country filters to it, a tally
  or matrix cell changes the view's settings, a day opens the **day drawer** (that night's hypnogram,
  hour-by-hour steps, heart rate through the day, workouts, routes and every measure).
  Esc closes, ←/→ step through days.
- **Export** the current view, with your filters and settings, as PDF, PNG or HTML.
- The whole state lives in the URL, so **Copy link** gives you a bookmark of exactly this view.

### Hikes

Every hiking workout with a GPS route gets its own page (**Your hikes →** on the results page, or `/jobs/<id>/hikes`).
A list of your hikes on the left drives three views:

![One hike: a five-day trek](docs/hikes.png)


- **All hikes:** climbing rate hike by hike, with a trend line; climbing rate by altitude band (every 1,000, 3,000 or
  5,000 ft, or 300, 1,000 or 1,500 m above sea level), year by year, one line per band; **how high, each day**, one
  stem per hiking day up to the highest point you stood on, coloured by region, with your biggest hikes labelled; average heart rate hike by hike; and totals year by year. Hover any
  dot for the hike (name, distance, climbing, top) and click it to open the hike.
- **One hike:** the route map (zoom with the buttons, a pinch or ⌘/Ctrl-scroll; nights are numbered; a dashed line is a
  ride or a stretch where the recording was paused) and the elevation profile, linked (hover one to see the spot on the other, with
  distance, time, elevation, heart rate, pace and grade), mile or kilometre splits, heart-rate zones, time going up
  against time coming down and, for a trek, each day with where you slept. Hover the profile for the distance and height
  at that spot; **drag across it** to measure a stretch (distance, climbing up and down, average grade, moving time),
  which is also drawn on the map. Summits and passes on the way are marked on the map and the profile with their
  heights, and the header gives the national park, state or province, country and trailhead. **Rename** a hike to give
  it your own name.
- **Compare:** tick hikes to compare them. Elevation gained against hours moving puts every hike on one graph, and you
  can compare going up with coming down. Walks of the same route are marked ×N: one click compares them all, mile by mile.

Hikes are **named** from map data that comes with the app, so your routes are never sent anywhere. A hike only gets a
name when the map is sure of it:
- **A named hiking route you followed** (from OpenStreetMap: the Manaslu Circuit, the Three Passes, the O Circuit,
  Colchuck Lake Trail...). Most of the hike must be on the route (70%, within 250 m) and most of the route walked
  (50%), so the O isn't mistaken for the W, which it shares half its path with, and a day on a long-distance trail
  isn't named for the trail. A multi-day trek is also named for a route it spent most of its time on (55%) when it walked
  50 km of it or nearly all of it: a variant of the Peaks of the Balkans, or Annapurna Base Camp with a side trek.
- **For a day hike, the summit or pass at its high point**: within 100 m of the top's height and 1 km of it along the way.

Otherwise the hike is named for where it was: the national park it was mostly in, or the state or province and the
country ("Himachal Pradesh, India"). Walks of the same hike share a name, and your own renames always win. The data:
about 44,000 named hiking routes (OpenStreetMap, © OpenStreetMap contributors, ODbL), 850,000 named summits, passes
and volcanoes and 7,000 national parks ([Overture Maps](https://overturemaps.org)), and states and provinces (Natural
Earth); see `healthposters/data/PLACES_LICENSE.md`. `packaging/build_places.py` rebuilds it.

Recordings are joined into whole hikes. A recording that starts within 2 hours and 300 m of where the last one
stopped is the same outing (an accidental stop). One that starts within 36 hours and 1 km of the last finish
continues a multi-day trek. This applies only if the trek had moved on, so day hikes from the same hotel stay separate.
A trek also goes on after a **transfer** (a ride of up to 60 km overnight, dashed on the map). This needs the day before
to have ended away from where it began, the next walk to go from one place to another, and the trek to have at least one
night walked on from where you slept. Once a trek has had such a night, it also goes on after a longer ride (up to 150 km),
or a rest day. A ride followed by walking the very next morning keeps the trek going whatever the day's shape (a loop
from the new place).
If the app gets it wrong, **Join with the hike before** (next to Rename) and **Split it before day N** (in the recordings
card) fix it by hand, and the change is kept. Nights are found from the times, so a workout paused overnight and resumed the
next morning is two days. A new day starts after a break of over 6 hours, or over 2 hours that runs past 4am.
Altitude glitches are smoothed over, for example the altitude reading 0 for a while after a pause. A stretch that drops
or jumps further than a walker could and then comes back is filled in, and a step that stays is lined up.
Exports loaded with an older version need loading again for this page (it needs each point's time).

### Sample data

```bash
healthposters demo sample-export.zip    # a fictional four-year Apple Health export
healthposters serve                         # then upload it, or click "Try it with sample data"
```

### Share it with friends (no Python needed)

The app can be packaged as a normal double-click app for Mac (Apple Silicon) and Windows, built by GitHub:

1. Merge a pull request into `main`. The **Build the app** workflow tests, builds `HealthPosters-Mac.zip` and
   `HealthPosters-Windows.zip`, and publishes them as a new release on the repository's Releases page with install
   steps (`packaging/RELEASE_NOTES.md`). Each merge takes the next patch version after the latest tag (v0.2.2 →
   v0.2.3); label the pull request `release:minor` or `release:major` for a bigger step, or `release:skip` for no
   release. To publish an exact version, push a tag instead, for example `git tag v1.0.0 && git push origin v1.0.0`.
2. Send your friend the download page, [himanjal.github.io/health-posters](https://himanjal.github.io/health-posters/)
   (from `site/`, published by the **Download page** workflow once Pages is set to *GitHub Actions* in the
   repository settings). It offers the Mac or Windows zip to match their computer. They unzip, double-click
   **Health Posters**, and the app opens in its own window on the drop page. The app isn't signed by Apple or Microsoft, so the first launch shows a one-time warning; the release
   notes explain how to get past it.
3. When you publish a newer tag, the app tells them a new version is available and links to it.

The app is the same web app in a window of its own (the system's web view, through `pywebview`: WebKit on a Mac,
Edge WebView2 on Windows). Closing the window quits. Without a web view it falls back to your browser and a small
window with Quit. `healthposters app` runs it from source (`pip install -e ".[app]"` for the window). PDF and PNG use
the Chrome or Edge already on the computer. It makes one network request of its own, to GitHub's releases API to
look for updates (set `HEALTHPOSTERS_NO_UPDATE_CHECK=1` to turn that off); health data never leaves the computer.
To build locally: `pip install pyinstaller pillow && python packaging/make_icon.py && pyinstaller packaging/healthposters.spec`.
The poster pictures and the coloured strip on the home page are drawn from the sample data by `python packaging/make_home_art.py`; run it again after changing those posters.

### Command line

```bash
healthposters build export.zip -o posters --name Alex --home US \
  --trip 2019-06-01,2019-06-14,IT \
  --chapter "Before,2022-01-01,2023-12-31" --chapter "After,2024-01-01,2025-06-30" \
  --event "2024-01-15,Left my job" \
  --formats html,pdf,png --dpi 300 --combined
```

### Find out why days have no location

```bash
healthposters diagnose export.zip --home GB            # every gap
healthposters diagnose export.zip --range 2025-06-05,2025-06-24
```

For each stretch without a location it prints which records exist on those days: sleep records by night (and whether they carry a time zone), workouts and GPS routes, the apps and devices that wrote data, and every metadata key. Counts and names only, never health values, so the output is safe to share.

### As a library

```python
from healthposters.loaders import load
from healthposters.posters import Options, generate
from healthposters.render import write

data = load("export.zip").with_places(home="US")
pages = generate(data, Options(person="Alex", units="metric"))
write(pages, "posters", formats=("pdf", "png"), dpi=300)
```

## How the numbers are worked out

- **Steps (Apple):** the Watch and iPhone both count steps. Adding them double-counts, so each day uses the larger of the per-device totals.
- **Locations.** Neither Apple nor Garmin keeps a location history, so every clue in the export is used, strongest first:

  | Source | Apple | Garmin |
  |---|---|---|
  | Time zone saved with each night of sleep | ✓ | – |
  | Time zone saved with each workout, or any other record that carries one | ✓ | – |
  | GPS: start of each workout route or .fit track (offline, from bundled country borders) | ✓ | ✓ |
  | Apple Watch stand hours: they start on the *local* hour, so half- and quarter-hour time zones (India +5:30, Nepal +5:45, …) show exactly, and a day at :30 can't have been in the USA | ✓ | – |
  | Daylight (watchOS 10+): the watch logs time in daylight with its moment in UTC, and the sun is up only in some places at a given moment. Rules out a country where the sun was down everywhere at that time | ✓ | – |
  | Your daily rhythm: when you move, in UTC. Picks between the country before and after a gap when their clocks differ by 2+ hours, and finds runs of 3+ days clearly lived on another country's clock (a trip hidden in a long stretch at home) | ✓ | – |
  | Start coordinates of each activity | – | ✓ |
  | Watch clock (local vs GMT time on daily summaries, sleep and activities): fills a gap between two countries when the day's UTC offset matches only one of them | – | ✓ |
  | Gap between two days in the same country: that country | ✓ | ✓ |
  | Home country and hand-added trips (your settings) | ✓ | ✓ |

  You can also add **Google Maps Timeline** (results page → “Fill gaps from Google Maps Timeline”, or `--timeline` on the command line). It reads the phone export (`Timeline.json`) and Google Takeout (`Semantic Location History`, `Records.json`), and fills only days the health export can’t place.

  **How the clock clues work.** Apple writes every timestamp in the time zone of the phone that made the export,
  so clock times can't show where you were, but the moment in UTC is right. Three things in your data follow the
  local clock or the sun: stand hours, daylight and the rhythm of your day. Before any of them is used, it is tested on
  your days whose place is known (rhythm: learn from half, check the other half, at a confidence that is right 98% of
  the time; daylight: used only if it was logged where the sun was down on at most 1% of those days). They then
  (1) choose between the countries on either side of a gap, stopping at days that fit neither (a third country you
  didn't record), and (2) stop a gap being filled with the country around it, or with your home country, when the
  day's own clues rule that country out. Each load reports how they did (*“Clock check on 1,332 days with a known
  place: …”*). For gaps they can't fill, the list of stretches without a location shows what the clues allow
  (“UTC+5:45 · not USA, like Nepal”; countries are listed if, on each day, one place in them had the sun up for all of that day's daylight, nearest first), and long stretches are split where the stand-hour minute changes, so a trip
  hidden inside a long gap shows as its own row.

  Time zones are read in any form Apple writes them: current and old names (`Asia/Calcutta`, `Asia/Katmandu`), and
  fixed offsets (`GMT+0530`), which give the day's exact UTC offset even though they name no country.

  Not usable: weather on workouts (temperature and humidity, no place), ECG files and record timestamps (Apple writes every time in the time zone of the phone that made the export), and guessing a country from rhythm alone (a time zone spans many countries, and the night-time heart-rate low was right only a third of the time). Countries that share a time zone with a neighbour (Kosovo uses Serbia's) show as the neighbour; fix those with a trip. The web page lists how many days each source placed and the share of days known per year.
- **Home country** fills days with no location that are probably at home: before your first or after your last recorded place, gaps of three weeks or more, and gaps next to a home day, except days whose own clues (stand hours, daylight) rule home out. A short gap between two foreign places (often a trek with the watch charging overnight) stays unknown; add it as a trip if you know it.
- **Sleep:** asleep time per night as detected by the watch; nights with under 2 hours are dropped (the watch was probably charging).
- **Climbing and highest point:** from GPS altitude of recorded activities, smoothed; GPS altitude can be off by a few hundred feet.
- **Hikes.** Climbing comes from the watch's barometer where the workout saved it (Apple's `HKElevationAscended`, the
  figure Apple Fitness shows); it is spread along the route in step with the climbing worked out from GPS altitude, so
  splits and days add up to it. The page says which was used. Without it, elevation is smoothed over 40 m of distance
  walked (a rolling median, then a mean), so points logged while standing still are averaged together, and climbing
  counts once the smoothed height has moved 1 m. Those settings came out closest to the barometer on 109 real hikes
  (median 2% over; most hikes within ±20%). Exports loaded before this version need loading again to get the barometer figures. *Moving* time leaves out
  stops (gaps over 5 minutes, or slower than 0.4 km/h). *Climbing rate* is height gained per hour on slopes steeper than 4%.
  *Going up* and *coming down* count moving time on slopes steeper than +3% and −3%. Heart rate at each point is the
  nearest watch reading within two minutes.
- **The same hike, walked again (×N).** Day hikes that start within 300 m of each other count as the same hike when the
  shorter keeps to the longer one's trail: at least 85% of it within 75 m of the longer one's path, and at least half as
  long. Going further one time still counts; a different trail from the same trailhead doesn't, even if it ends in the
  same place. Each group is built around its longest walk, so a short stroll up a shared approach can't join two trails.
- **Fitness score.** Each measure (VO2 max 25%, resting heart rate 20%, HRV 15%, steps 15%, exercise minutes 10%,
  sleep 10%, walking speed 5%) is smoothed over a trailing window (28 days by default), then scored 0–100 as its
  percentile within *your own* history, flipped where lower is better (resting heart rate). The score is the weighted
  mean of the measures present that day, and a day needs at least 40% of the total weight to be scored. It is a
  personal, relative number: 70 means "fitter than 70% of my own days", not a medical or population benchmark.
  Weights and the window can be changed in the dashboard.
- **What moves together:** Spearman rank correlation day by day (or of each day vs. the median of your previous 28
  days, to remove slow trends), optionally with a lag. Pairs that are the same thing measured twice (steps and
  distance, bedtime and sleep length, …) are never featured. Correlation, not cause.
- **Sleep stages:** Apple Watch (watchOS 9+) deep, core, REM and awake; Garmin's light sleep is shown as core.
- **Times of day** (week clock, workouts) use the local time of the place you were in that day.
- **Chapters:** medians, so one unusual week doesn't swing a bar. Posters describe differences; none of them claims a cause.

## Data sources: status

- **Apple Health:** tested end to end on a real 2.3 GB export (2,900 days, 180 routes): about 50 s and under 200 MB of memory, streamed in a single pass.
- **Garmin Connect:** built against Garmin's documented export layout (`UDSFile`, `sleepData`, `summarizedActivities`, `MetricsMaxMetData`, uploaded `.fit` files) and tested on synthetic files only. Field names vary between export versions, so every lookup tries several spellings. If a real export doesn't load, please open an issue with the file *names* (not contents) from your zip.

## Adding a poster

Posters are plugins. Create a module in `healthposters/posters/`, import it in `posters/__init__.py`, and register a class:

```python
from .base import Poster, Options, page, svg, register, tip

@register
class MyPoster(Poster):
    id = "my_poster"
    title = "My poster"
    description = "One line for the app."

    group = "Heart"                      # where it sits in the dashboard

    @classmethod
    def available(cls, data):
        return data.has("hrv", 60), "Needs 60 days of HRV."

    @classmethod
    def params(cls, data):               # optional: settings shown in the dashboard
        return [{"key": "window", "label": "Smoothing", "type": "select",
                 "options": [["7", "1 week"], ["28", "4 weeks"]], "default": "28"}]

    @classmethod
    def render(cls, data, opts: Options):
        window = int(cls.p(data, opts, "window"))   # validated value, or the default
        mark = f'<circle r="4" {tip("12 May 2024 | HRV 54 ms", day="2024-05-12")}/>'
        body = svg(736, 600, mark, "Description for screen readers")
        return [("my-poster", page(opts.kicker("KICKER"), "Title", "Subtitle", body, "How it's calculated."))]
```

Interactivity is plain data attributes, so posters stay printable: `tip(...)` writes them. A tooltip (lines split on
`|`), `data-day` opens the day drawer, `data-filter="country=IT"` / `"year=2024"` / `"month=2024-05"` sets a filter, and `data-param="x=steps"`
changes a setting. Large invisible hover targets should only be drawn when `opts.interactive` is true (it is false
for PDF/PNG).

Posters read only the canonical `HealthData` model (`healthposters/model.py`):

| Table | Contents |
|---|---|
| `daily` | One row per day: every measure in `METRICS` (steps, distance, flights, energy, exercise and stand minutes, daylight, resting/walking HR, HRV, VO2 max, walking speed, HR recovery, respiratory rate, SpO2, wrist temperature, headphone level, weight) |
| `nights` | Onset, wake, hours asleep, deep/core/REM/awake hours, time zone |
| `sleep_segments` | Every stage segment of every night |
| `steps_hourly` | Steps per UTC hour (shift to local time with `data.local_bins`) |
| `workouts` | Start, kind, duration, energy, distance, average/max HR |
| `rings` | Daily move/exercise/stand values and goals |
| `places`, `tracks`, `hr_profile`, `profile` | Country per day, GPS routes, heart rate by half-hour, date of birth/sex |

`data.daily_plus()` adds night measures (sleep, bedtime, wake time, deep, REM) aligned to the wake day,
`data.filter(...)` returns a filtered copy, and `healthposters/metrics.py` holds the fitness score, records and
correlations. A new data source means writing one loader that fills that model.

## Tests

```bash
python -m pip install -e ".[dev,render]"
pytest
```

The tests build small synthetic Apple and Garmin exports, load them, draw every poster with every setting,
check the fitness score against the sample data's story (it dips during the injury and peaks at the race),
render a PDF and PNG, and drive the web app and the dashboard API from upload to export.

## Privacy

Your health data never leaves your computer. The app reads the export, draws the posters and serves the
dashboard from your own machine; there is no server, account or cloud copy. Fonts, country borders and place
names are bundled, so it works with no internet connection, and poster files embed their font. The only
request the app ever makes is a check for a newer version on GitHub, which carries none of your data
(set `HEALTHPOSTERS_NO_UPDATE_CHECK=1` to turn it off). Your exports and posters stay in `~/.healthposters`
until you delete them.

## License

MIT
