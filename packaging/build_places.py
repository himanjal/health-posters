"""Build the map data the Hikes page uses to name hikes (run by hand; the output is committed).

    python packaging/build_places.py extract   # download from Overture Maps (anonymous S3, ~45 GB read)
    python packaging/build_places.py routes    # named hiking routes from the OpenStreetMap planet (AWS, ~60 GB read)
    python packaging/build_places.py pack      # write healthposters/data/{routes,parks,regions}.json.gz, pois.tsv.gz

Sources:
- Overture Maps (https://overturemaps.org), release ``RELEASE``: summits, volcanoes, hills and passes
  (``base/land``), national parks (``base/land_use``), hiking trails and trailheads (``places``).
  Overture's data is under ODbL / CDLA Permissive; see ``healthposters/data/PLACES_LICENSE.md``.
- OpenStreetMap hiking route relations (``route=hiking`` with a name, at least ``ROUTE_MIN_KM``
  across), from the planet file on AWS Open Data; © OpenStreetMap contributors, ODbL.
- Natural Earth 1:10m states and provinces (public domain).

Needs ``pyarrow`` and ``shapely`` (build only; the app reads the packed files with numpy).
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RELEASE = "2026-11-18.0"
WORK = Path(os.environ.get("PLACES_WORK", "build/places"))
OUT = Path(__file__).resolve().parent.parent / "healthposters" / "data"
NE_REGIONS = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_1_states_provinces.geojson"
LAND = {"peak", "volcano", "saddle", "hill"}
ROUTE_MIN_KM = 4.0          # a route's bounding box must be at least this wide or tall
ROUTE_TOL = 0.0004          # degrees (~40 m): how much route lines are simplified when read
ROUTE_PACK_TOL = 0.0008     # degrees (~80 m): and when packed into the app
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


PLANET = "osm-pds/planet/planet-latest.orc"     # OpenStreetMap on AWS Open Data (anonymous S3)


def _planet():
    import pyarrow.fs as fs
    import pyarrow.orc as orc
    s3 = fs.S3FileSystem(anonymous=True, region="us-east-1", proxy_options=os.environ.get("HTTPS_PROXY"))
    return lambda: orc.ORCFile(s3.open_input_file(PLANET))


def routes():
    """Named hiking routes from the OpenStreetMap planet file (nodes, then ways, then relations, each
    sorted by id): read the route relations, then only the ways they use, then only those ways'
    points; join them into lines and simplify."""
    import math
    import numpy as np
    import pyarrow.compute as pc
    import shapely
    dst = WORK / "routes"
    dst.mkdir(parents=True, exist_ok=True)
    opener = _planet()
    f = opener()
    n = f.nstripes
    kind = {}
    first = lambda k: kind.setdefault(k, f.read_stripe(k, columns=["type"]).column("type")[0].as_py())

    def start_of(t, lo=0, hi=None):     # the first stripe whose first row is of type t or later
        order = {"node": 0, "way": 1, "relation": 2}
        hi = n if hi is None else hi
        while lo < hi:
            m = (lo + hi) // 2
            if order[first(m)] < order[t]:
                lo = m + 1
            else:
                hi = m
        return max(0, lo - 1)
    w0, r0 = start_of("way"), start_of("relation")
    print("stripes: ways from", w0, "relations from", r0, "of", n, flush=True)

    # 1. route relations
    rel_f = dst / "relations.json"
    if not rel_f.exists():
        rels = {}
        for k in range(r0, n):
            t = f.read_stripe(k, columns=["id", "type", "tags", "members"]).to_pylist()
            for row in t:
                if row["type"] != "relation":
                    continue
                tags = dict(row["tags"] or [])
                if tags.get("type") in ("route", "superroute") and (tags.get("route") in ("hiking", "foot", "trekking") or tags.get("type") == "superroute"):
                    rels[row["id"]] = {"tags": {k2: v for k2, v in tags.items() if k2 in ("name", "name:en", "network", "route", "type")},
                                       "ways": [m["ref"] for m in row["members"] or [] if m["type"] == "way"],
                                       "rels": [m["ref"] for m in row["members"] or [] if m["type"] == "relation"]}
        rel_f.write_text(json.dumps(rels))
    rels = {int(k): v for k, v in json.loads(rel_f.read_text()).items()}
    hiking = {k for k, v in rels.items() if v["tags"].get("route") in ("hiking", "foot", "trekking")}
    # a superroute (or a route made of routes) gets the ways of its hiking parts
    for k, v in rels.items():
        for sub in v["rels"]:
            if sub in hiking:
                v["ways"] += rels[sub]["ways"]
    named = {k: v for k, v in rels.items() if (v["tags"].get("name") or v["tags"].get("name:en")) and v["ways"]
             and (k in hiking or any(s in hiking for s in v["rels"]))}
    print("named routes", len(named), flush=True)
    want_w = np.unique(np.fromiter((w for v in named.values() for w in v["ways"]), dtype=np.int64))

    from concurrent.futures import ThreadPoolExecutor
    import threading
    local = threading.local()

    def ff():
        if not hasattr(local, "f"):
            local.f = opener()
        return local.f

    # 2. their ways: id -> node ids
    way_f = dst / "ways.npz"
    if not way_f.exists():
        def ways(k):
            st = ff().read_stripe(k, columns=["id", "type"])
            ids = st.column("id").to_numpy()
            hit = np.flatnonzero(np.isin(ids, want_w) & (pc.equal(st.column("type"), "way").to_numpy(zero_copy_only=False)))
            if not len(hit):
                return [], []
            nds = ff().read_stripe(k, columns=["nds"]).column("nds").take(hit).to_pylist()
            return ids[hit].tolist(), [[x["ref"] for x in nd] for nd in nds]
        wid, wnd = [], []
        with ThreadPoolExecutor(8) as ex:
            for k, (a, b) in enumerate(ex.map(ways, range(w0, r0 + 1))):
                wid += a; wnd += b
                if k % 100 == 0:
                    print("ways", k, "/", r0 - w0 + 1, len(wid), flush=True)
        lens = np.array([len(x) for x in wnd]); flat = np.fromiter((r for x in wnd for r in x), dtype=np.int64)
        np.savez(way_f, id=np.array(wid, dtype=np.int64), len=lens, nds=flat)
    W = dict(np.load(way_f))           # into memory: an .npz re-reads its file on every access
    want_n = np.unique(W["nds"])
    print("ways", len(W["id"]), "points", len(want_n), flush=True)

    # 3. their points
    node_f = dst / "nodes.npz"
    if not node_f.exists():
        def nodes(k):
            st = ff().read_stripe(k, columns=["id", "type"])
            ids = st.column("id").to_numpy()
            pos = np.searchsorted(want_n, ids); pos[pos >= len(want_n)] = 0
            # the stripe where nodes end also holds ways, whose ids overlap node ids
            hit = np.flatnonzero((want_n[pos] == ids) & pc.equal(st.column("type"), "node").to_numpy(zero_copy_only=False))
            if not len(hit):
                return None
            st = ff().read_stripe(k, columns=["lat", "lon"])
            la = pc.cast(st.column("lat").take(hit), "float64").to_numpy(); lo = pc.cast(st.column("lon").take(hit), "float64").to_numpy()
            return ids[hit], la, lo
        # in blocks of 100 stripes, each saved, so a stopped run picks up where it was
        for c0 in range(0, w0 + 1, 100):
            part = dst / f"nodes_{c0:05d}.npz"
            if part.exists():
                continue
            I, LA, LO = [np.zeros(0, np.int64)], [np.zeros(0)], [np.zeros(0)]
            with ThreadPoolExecutor(8) as ex:
                for r in ex.map(nodes, range(c0, min(c0 + 100, w0 + 1))):
                    if r is not None:
                        I.append(r[0]); LA.append(r[1]); LO.append(r[2])
            np.savez(part, id=np.concatenate(I), lat=np.concatenate(LA), lon=np.concatenate(LO))
            print("nodes", min(c0 + 100, w0 + 1), "/", w0 + 1, flush=True)
        parts = [np.load(f) for f in sorted(dst.glob("nodes_0*.npz"))]
        np.savez(node_f, id=np.concatenate([q["id"] for q in parts]), lat=np.concatenate([q["lat"] for q in parts]),
                 lon=np.concatenate([q["lon"] for q in parts]))
    N = dict(np.load(node_f))
    order = np.argsort(N["id"]); nid, nla, nlo = N["id"][order], N["lat"][order], N["lon"][order]

    # 4. lines
    starts = np.r_[0, np.cumsum(W["len"])[:-1]]
    wpos = {int(w): j for j, w in enumerate(W["id"])}
    rows = []
    wnds, wlen = W["nds"], W["len"]
    for c, (rid, v) in enumerate(named.items()):
        if c % 20000 == 0:
            print("lines", c, "/", len(named), flush=True)
        lines = []
        for w in v["ways"]:
            j = wpos.get(w)
            if j is None:
                continue
            refs = wnds[starts[j]:starts[j] + wlen[j]]
            p = np.searchsorted(nid, refs); p[p >= len(nid)] = 0
            ok = nid[p] == refs
            if ok.sum() >= 2:
                lines.append(list(zip(nlo[p[ok]], nla[p[ok]])))
        if not lines:
            continue
        xs = [c[0] for l in lines for c in l]; ys = [c[1] for l in lines for c in l]
        wkm = (max(xs) - min(xs)) * 111.32 * math.cos(math.radians((max(ys) + min(ys)) / 2)); hkm = (max(ys) - min(ys)) * 110.57
        if max(wkm, hkm) < ROUTE_MIN_KM:
            continue
        geo = shapely.line_merge(shapely.MultiLineString(lines)).simplify(ROUTE_TOL)
        parts = [list(g.coords) for g in getattr(geo, "geoms", [geo]) if g.length > 0]
        t = v["tags"]
        rows.append(json.dumps({"id": rid, "name": t.get("name:en") or t["name"], "network": t.get("network", ""),
                                "parts": [[int(round(c * 1e4)) for pt in p for c in pt[:2]] for p in parts]}))
    (dst / "geom_planet.jsonl").write_text("\n".join(rows), encoding="utf-8")
    print("routes written", len(rows), flush=True)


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
    # hiking routes: points as steps from the one before (small numbers, so they pack small);
    # a route mapped twice under one name in one place is kept once
    seen, rts = set(), []
    for f in sorted((WORK / "routes").glob("geom_*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            p0 = r["parts"][0]
            key = (r["name"], round(p0[0] / 1e4, 1), round(p0[1] / 1e4, 1), sum(len(p) for p in r["parts"]) // 20)
            if key in seen:
                continue
            seen.add(key)
            enc = []
            geo = shapely.MultiLineString([list(zip(p[0::2], p[1::2])) for p in r["parts"] if len(p) >= 4])
            geo = shapely.line_merge(geo).simplify(ROUTE_PACK_TOL * 1e4)       # matching works to 250 m
            for g in getattr(geo, "geoms", [geo]):
                c = [int(v) for pt in g.coords for v in pt[:2]]
                if len(c) >= 4:
                    enc.append([c[0], c[1]] + [c[i] - c[i - 2] for i in range(2, len(c))])
            if not enc:
                continue
            rts.append([r["name"], enc])
    rts.sort(key=lambda r: (round(r[1][0][1] / 1e5), round(r[1][0][0] / 1e5)))   # nearby routes together
    (OUT / "routes.json.gz").write_bytes(gzip.compress(json.dumps(rts, separators=(",", ":"), ensure_ascii=False).encode(), 9, mtime=0))
    print("routes", len(rts), (OUT / "routes.json.gz").stat().st_size)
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
    {"extract": extract, "routes": routes, "pack": pack}[sys.argv[1] if len(sys.argv) > 1 else "pack"]()
