"""Build the map data the Hikes page uses to name hikes (run by hand; the output is committed).

    python packaging/build_places.py extract   # download from Overture Maps (anonymous S3, ~45 GB read)
    python packaging/build_places.py pack      # write healthposters/data/{pois.tsv.gz,parks.json.gz,regions.json.gz}

Sources:
- Overture Maps (https://overturemaps.org), release ``RELEASE``: summits, volcanoes, hills and passes
  (``base/land``), national parks (``base/land_use``), hiking trails and trailheads (``places``).
  Overture's data is under ODbL / CDLA Permissive; see ``healthposters/data/PLACES_LICENSE.md``.
- Natural Earth 1:10m states and provinces (public domain).

Needs ``pyarrow`` and ``shapely`` (build only; the app reads the packed files with numpy).
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RELEASE = "2026-11-18.0"
WORK = Path(os.environ.get("PLACES_WORK", "build/places"))
OUT = Path(__file__).resolve().parent.parent / "healthposters" / "data"
NE_REGIONS = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_1_states_provinces.geojson"
LAND = {"peak", "volcano", "saddle", "hill"}
PLACES = {"hiking_trail"}


def _s3():
    import pyarrow.fs as fs
    return fs.S3FileSystem(anonymous=True, region="us-west-2", proxy_options=os.environ.get("HTTPS_PROXY"))


def _files(s3, theme, typ):
    import pyarrow.fs as fs
    base = f"overturemaps-us-west-2/release/{RELEASE}/theme={theme}/type={typ}"
    return sorted(i.path for i in s3.get_file_info(fs.FileSelector(base)) if i.path.endswith(".parquet"))


def _each(files, dst, fn, threads=8):
    dst.mkdir(parents=True, exist_ok=True)

    def one(k):
        out = dst / f"{k:03d}.tsv"
        if out.exists():
            return
        rows = fn(files[k])
        out.with_suffix(".tmp").write_text("\n".join(rows), encoding="utf-8")
        out.with_suffix(".tmp").rename(out)
        print(dst.name, k, len(rows), flush=True)
    with ThreadPoolExecutor(threads) as ex:
        list(ex.map(one, range(len(files))))


def extract():
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    import shapely
    s3 = _s3()
    clean = lambda s: s.replace("\t", " ").replace("\n", " ").strip()

    def label(n):
        """The English name where Overture has one (most summits in Nepal are named in Devanagari first)."""
        if not n:
            return None
        en = (n.get("common") or {}).get("en") if isinstance(n.get("common"), dict) else None
        if en is None and isinstance(n.get("common"), list):
            en = next((v for k, v in n["common"] if k == "en"), None)
        return clean(en or n.get("primary") or "") or None

    def land(path):
        pf, rows = pq.ParquetFile(path, filesystem=s3), []
        for rg in range(pf.num_row_groups):
            tb = pf.read_row_group(rg, columns=["class", "names", "elevation", "bbox"])
            tb = tb.filter(pc.fill_null(pc.is_in(tb["class"], value_set=pa.array(sorted(LAND))), False))
            for c, n, e, b in zip(*(tb[x].to_pylist() for x in ("class", "names", "elevation", "bbox"))):
                if label(n):
                    rows.append(f"{c}\t{label(n)}\t{(b['ymin'] + b['ymax']) / 2:.5f}\t{(b['xmin'] + b['xmax']) / 2:.5f}\t{'' if e is None else int(e)}")
        return rows

    def places(path):
        pf, rows = pq.ParquetFile(path, filesystem=s3), []
        for rg in range(pf.num_row_groups):
            tb = pf.read_row_group(rg, columns=["taxonomy", "names", "bbox", "confidence"])
            m = pc.is_in(pc.struct_field(tb["taxonomy"], "primary"), value_set=pa.array(sorted(PLACES)))
            tb = tb.filter(pc.fill_null(m, False))
            for n, b, cf in zip(*(tb[x].to_pylist() for x in ("names", "bbox", "confidence"))):
                if label(n) and (cf or 0) >= 0.5:
                    rows.append(f"trail\t{label(n)}\t{(b['ymin'] + b['ymax']) / 2:.5f}\t{(b['xmin'] + b['xmax']) / 2:.5f}\t")
        return rows

    def parks(path):
        pf, rows = pq.ParquetFile(path, filesystem=s3), []
        for rg in range(pf.num_row_groups):
            m = pc.fill_null(pc.equal(pf.read_row_group(rg, columns=["class"])["class"], "national_park"), False)
            if not pc.any(m).as_py():
                continue
            tb = pf.read_row_group(rg, columns=["names", "geometry"]).filter(m)
            for n, g in zip(tb["names"].to_pylist(), tb["geometry"].to_pylist()):
                geo = shapely.from_wkb(g).simplify(0.003)
                if label(n) and not geo.is_empty and geo.area >= 1e-6:
                    rows.append(json.dumps({"name": label(n), "wkt": shapely.to_wkt(geo, rounding_precision=4)}))
        return rows

    _each(_files(s3, "base", "land"), WORK / "land", land)
    _each(_files(s3, "places", "place"), WORK / "places", places)
    _each(_files(s3, "base", "land_use"), WORK / "parks", parks, threads=6)
    if not (WORK / "regions.geojson").exists():
        urllib.request.urlretrieve(NE_REGIONS, WORK / "regions.geojson")


def _rings(geo, tol):
    """[[hole, flat lon/lat * 1000 as ints], ...] for a (multi)polygon."""
    import shapely
    geo = shapely.make_valid(geo.simplify(tol))
    polys = [g for g in getattr(geo, "geoms", [geo]) if g.geom_type == "Polygon" and g.area > tol * tol]
    out = []
    for p in polys:
        for hole, ring in [(0, p.exterior)] + [(1, r) for r in p.interiors]:
            xy = [int(round(v * 1000)) for c in ring.coords for v in c[:2]]
            if len(xy) >= 8:
                out.append([hole, xy])
    return out


def pack():
    import shapely
    # summits, passes, trails: one line each, the largest kinds de-duplicated by name and place
    seen, lines = set(), []
    for part in ("land", "places"):
        for f in sorted((WORK / part).glob("*.tsv")):
            for line in f.read_text(encoding="utf-8").splitlines():
                p = line.split("\t")
                if len(p) < 4:
                    continue
                key = (p[0], p[1], round(float(p[2]), 3), round(float(p[3]), 3))
                if key in seen:
                    continue
                seen.add(key)
                lat, lon = float(p[2]), float(p[3])
                lines.append(f"{p[0]}\t{p[1]}\t{lat:.4f}\t{lon:.4f}\t{p[4] if len(p) > 4 else ''}")
    lines.sort(key=lambda s: (round(float(s.split('\t')[2])), round(float(s.split('\t')[3]))))  # nearby rows together: smaller file
    (OUT / "pois.tsv.gz").write_bytes(gzip.compress("\n".join(lines).encode("utf-8"), 9, mtime=0))
    print("pois", len(lines), (OUT / "pois.tsv.gz").stat().st_size)

    # national parks: one entry per name, its pieces merged
    by = {}
    for f in sorted((WORK / "parks").glob("*.tsv")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                try:
                    g = shapely.make_valid(shapely.from_wkt(r["wkt"]))
                except shapely.errors.GEOSException:
                    continue
                polys = [x for x in getattr(g, "geoms", [g]) if x.geom_type in ("Polygon", "MultiPolygon")]
                if polys:
                    by.setdefault(r["name"], []).extend(polys)
    parks = []
    for name, geos in sorted(by.items()):
        try:
            rings = _rings(shapely.union_all(geos), 0.002)
        except shapely.errors.GEOSException:
            rings = [r for g in geos for r in _rings(g, 0.002)]
        if rings:
            parks.append([name, "", rings])
    (OUT / "parks.json.gz").write_bytes(gzip.compress(json.dumps(parks, separators=(",", ":")).encode(), 9, mtime=0))
    print("parks", len(parks), (OUT / "parks.json.gz").stat().st_size)

    # states and provinces
    gj = json.loads((WORK / "regions.geojson").read_text(encoding="utf-8"))
    regions = []
    for ft in gj["features"]:
        pr = ft["properties"]
        name = pr.get("name_en") or pr.get("name")
        if not name or not ft.get("geometry"):
            continue
        rings = _rings(shapely.geometry.shape(ft["geometry"]), 0.01)
        if rings:
            regions.append([name, pr.get("type_en") or "Region", rings])
    (OUT / "regions.json.gz").write_bytes(gzip.compress(json.dumps(regions, separators=(",", ":")).encode(), 9, mtime=0))
    print("regions", len(regions), (OUT / "regions.json.gz").stat().st_size)


if __name__ == "__main__":
    {"extract": extract, "pack": pack}[sys.argv[1] if len(sys.argv) > 1 else "pack"]()
