# Health posters

Turn an **Apple Health** or **Garmin Connect** export into print-ready infographic
posters (18×24 in, PDF and PNG up to 300 DPI). It runs as a small web app on your
own computer: drop in your export, preview the posters, download them. Nothing is
uploaded anywhere.

| Calendar | Year wrapped | Steps by country |
|---|---|---|
| ![](docs/example-calendar.png) | ![](docs/example-wrapped-2024.png) | ![](docs/example-steps-by-country.png) |

*(Examples drawn from synthetic sample data.)*

## The posters

| Poster | What it shows | Needs |
|---|---|---|
| **Every day, one square** | Calendar of every day shaded by steps; GPS-activity days outlined | 60+ days of steps |
| **Year wrapped** | One page per year: steps, biggest day, climbing, highest point, countries, distance, calmest month, typical night, and the year as a bar strip | A year with 120+ days of steps |
| **The resting heartbeat** | Resting heart rate as a seismograph, one row per year | 60+ days of resting HR |
| **Steps by country** | Bubble chart, area = total steps per country, plus a table of every country | Locations in 2+ countries |
| **Chapters / years side by side** | Medians of steps, resting HR, HRV, sleep, walking speed, VO2 max, flights and distance across periods you choose (default: your last three years) | Two periods with data |
| **Light paintings** | Every GPS route traced as a glowing line on black (hikes if you have 12+, otherwise all activities) | 4+ GPS activities |
| **The shape of my day** | A 24-hour radial clock of typical heart rate at each time of day, one loop per chapter/year | Intraday heart rate (Apple Watch) |
| **A day in each country** | Every day as a dot, grouped by country, sorted by the typical day | Locations in 2+ countries |
| **How I slept, where** | Typical bedtime to waking in each country, shaded by how often you were asleep at each hour | Sleep in 2+ countries |
| **Every day, every step** | Every day as one bar (height = steps, colour = where you were), one row per year, with your moments and your biggest day labelled | 60+ days of steps |
| **The journey, one arc at a time** | Every move between places drawn as arcs, plus every stay listed by year | 3+ places |

A poster whose data is missing is skipped, and the app tells you why.

## Install

Python 3.10+.

```bash
git clone https://github.com/himanjal/health-posters.git
cd health-posters
python3 -m venv .venv && source .venv/bin/activate   # macOS/Linux; on Windows: .venv\Scripts\activate
python -m pip install -e ".[all]"     # web app + PDF/PNG + Garmin GPS + offline geocoding
python -m playwright install chromium # one-time browser download for PDF/PNG
```

In a new terminal, run `source .venv/bin/activate` again before using `healthposters`.

The minimal install (`python -m pip install -e .`) previews posters as HTML. The extras are:

| Extra | Adds |
|---|---|
| `render` | PDF and PNG output (Playwright + Chromium) |
| `garmin` | GPS tracks from Garmin `.fit` files (`fitparse`) |
| `geo` | Countries from Garmin activity coordinates (`reverse_geocoder`, offline) |

For the nicest type, install the free **DM Sans** font; otherwise a system sans-serif is used.

## Use it

### Web app

```bash
healthposters serve              # opens http://127.0.0.1:8765
```

1. Export your data:
   - **Apple:** iPhone → Health → your picture → *Export All Health Data*. AirDrop or save the `export.zip`.
   - **Garmin:** account.garmin.com → *Data Management* → *Export Your Data*. Garmin emails a zip link.
2. Choose the file, or paste its path (faster for multi-GB Apple exports).
3. Optional: your name, units, a **home country** to fill days with no recorded location, **trips** to add by hand
   (`2018-12-27, 2019-01-14, IN`), **chapters** to compare (`Old job, 2021-01-01, 2024-02-29`), and **moments** to label on timelines (`2024-01-15, Left my job`).
4. Preview, change options and redraw (no re-reading), then download single posters or everything as a zip.

Exports and posters are kept in `~/.healthposters/jobs` (change with `HEALTHPOSTERS_HOME`) until you delete them on the page.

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
  | GPS: start of each workout route or .fit track (offline, needs the `geo` extra) | ✓ | ✓ |
  | Start coordinates of each activity | – | ✓ |
  | Watch clock (local vs GMT time on daily summaries, sleep and activities): fills a gap between two countries when the day's UTC offset matches only one of them | – | ✓ |
  | Gap between two days in the same country: that country | ✓ | ✓ |
  | Home country and hand-added trips (your settings) | ✓ | ✓ |

  You can also add **Google Maps Timeline** (results page → “Fill gaps from Google Maps Timeline”, or `--timeline` on the command line). It reads the phone export (`Timeline.json`) and Google Takeout (`Semantic Location History`, `Records.json`), and fills only days the health export can’t place.

  Not usable: weather on workouts (temperature and humidity, no place), ECG files and record timestamps (Apple writes every time in the time zone of the phone that made the export), and heart-rate rhythm (tested: guessing the time zone from the night-time low was right only a third of the time, so it isn't used). Countries that share a time zone with a neighbour (Kosovo uses Serbia's) show as the neighbour; fix those with a trip. The web page lists how many days each source placed and the share of days known per year.
- **Home country** fills days with no location that are probably at home: before your first or after your last recorded place, gaps of three weeks or more, and gaps next to a home day. A short gap between two foreign places (often a trek with the watch charging overnight) stays unknown; add it as a trip if you know it.
- **Sleep:** asleep time per night as detected by the watch; nights with under 2 hours are dropped (the watch was probably charging).
- **Climbing and highest point:** from GPS altitude of recorded activities, smoothed; GPS altitude can be off by a few hundred feet.
- **Chapters:** medians, so one unusual week doesn't swing a bar. Posters describe differences; none of them claims a cause.

## Data sources: status

- **Apple Health:** tested end to end on a real 2.3 GB export (2,900 days, 180 routes): about 50 s and under 200 MB of memory, streamed in a single pass.
- **Garmin Connect:** built against Garmin's documented export layout (`UDSFile`, `sleepData`, `summarizedActivities`, `MetricsMaxMetData`, uploaded `.fit` files) and tested on synthetic files only. Field names vary between export versions, so every lookup tries several spellings. If a real export doesn't load, please open an issue with the file *names* (not contents) from your zip.

## Adding a poster

Posters are plugins. Create a module in `healthposters/posters/`, import it in `posters/__init__.py`, and register a class:

```python
from .base import Poster, Options, page, svg, register

@register
class MyPoster(Poster):
    id = "my_poster"
    title = "My poster"
    description = "One line for the app."

    @classmethod
    def available(cls, data):
        return data.has("hrv", 60), "Needs 60 days of HRV."

    @classmethod
    def render(cls, data, opts: Options):
        body = svg(736, 600, "...", "Description for screen readers")
        return [("my-poster", page("KICKER", "Title", "Subtitle", body, "How it's calculated."))]
```

Posters read only the canonical `HealthData` model (`healthposters/model.py`): a `daily`
table (steps, distance, flights, active energy, resting HR, HRV, VO2 max, walking speed,
weight), `nights` (onset, wake, hours asleep, time zone), `places` (country per day),
`hr_profile` (heart rate by half-hour) and GPS `tracks`. A new data source means writing one loader that fills that model.

## Tests

```bash
python -m pip install -e ".[dev,render]"
pytest
```

The tests build small synthetic Apple and Garmin exports, load them, draw every poster,
render a PDF and PNG, and drive the web app from upload to download.

## Privacy

All processing happens locally. The app makes no network requests apart from loading
the DM Sans web font for previews. Your export and posters stay in `~/.healthposters`
until you delete them.

## License

MIT
