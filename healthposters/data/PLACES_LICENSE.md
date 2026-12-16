# Map data used to name hikes

`routes.json.gz`, `pois.tsv.gz`, `parks.json.gz` and `regions.json.gz` are built by `packaging/build_places.py`.

- **Hiking routes** (`routes.json.gz`): named hiking route relations from
  [OpenStreetMap](https://www.openstreetmap.org/copyright) (the planet file on AWS Open Data, December 2026).
  © OpenStreetMap contributors, available under the
  [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/); this file is a derived database
  offered under the same licence.

- **Summits, passes and national parks** (`pois.tsv.gz`, `parks.json.gz`): from the
  [Overture Maps Foundation](https://overturemaps.org) release 2026-11-18.0, `base` theme, which
  includes data from OpenStreetMap. © OpenStreetMap contributors, available under the
  [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/). These files are a
  derived database and are offered under the same licence.
- **Hiking trails and trailheads** (in `pois.tsv.gz`): from the Overture Maps `places` theme,
  under [CDLA Permissive 2.0](https://cdla.dev/permissive-2-0/).
- **States and provinces** (`regions.json.gz`): [Natural Earth](https://www.naturalearthdata.com),
  public domain.

The app reads these files on your computer. Your routes are never sent anywhere to be named.
