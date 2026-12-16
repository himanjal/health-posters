"""The Explore dashboard: every poster as a live view you can filter, tune and drill into.

JSON endpoints under ``/jobs/<jid>/api``:

* ``meta`` – views (with their settings), countries, years, the overview series
* ``view/<id>`` – one view's HTML for the current filters and settings
* ``day/<YYYY-MM-DD>`` – everything recorded on one day
* ``export/<id>.<pdf|png>`` – the current view as a print-ready poster

Filters and settings travel as query parameters: ``start``, ``end`` (ISO dates),
``countries`` (comma-separated ISO codes, ``??`` for days with no location),
``days`` (``all`` | ``weekdays`` | ``weekends``) and ``p.<setting>=<value>``.
"""
from __future__ import annotations

import os
import pickle
import shutil
import threading
import time

import numpy as np
import pandas as pd
from flask import abort, jsonify, make_response, render_template_string, request, send_file

from .. import __version__
from .. import metrics as M
from ..dates import when as fmt_when
from ..geo import country_name
from ..model import METRICS
from ..posters import Options, REGISTRY, catalogue
from ..render import playwright_ok, write

_CACHE: dict[str, tuple[float, object]] = {}
_LOCK = threading.Lock()


def load_job_data(jid, job_dir, meta):
    """The job's parsed export with its location settings applied, cached in memory."""
    m = meta(jid)
    stamp = float(m.get("built") or 0)
    with _LOCK:
        hit = _CACHE.get(jid)
        if hit and hit[0] == stamp:
            return hit[1]
    d = job_dir(jid)
    p = os.path.join(d, "data.pkl")
    if not os.path.exists(p):
        abort(409, "This export is still loading.")
    with open(p, "rb") as f:
        data = pickle.load(f)
    o = m.get("options") or {}
    extra = None
    tl = os.path.join(d, "timeline.pkl")
    if os.path.exists(tl):
        extra = pd.read_pickle(tl)
    data = data.with_places(o.get("home"), o.get("overrides"), extra)
    with _LOCK:
        if len(_CACHE) > 3:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[jid] = (stamp, data)
    return data


def forget(jid):
    with _LOCK:
        _CACHE.pop(jid, None)


def options_for(m, pid=None, args=None, interactive=True) -> Options:
    o = m.get("options") or {}
    params = {}
    if pid and args is not None:
        params[pid] = {k[2:]: v for k, v in args.items() if k.startswith("p.")}
    return Options(units=o.get("units") or "imperial", person=o.get("person", ""), chapters=[tuple(c) for c in o.get("chapters", [])],
                   events=[tuple(e) for e in o.get("events", [])], params=params, interactive=interactive)


def apply_filters(data, args):
    start = (args.get("start") or "").strip() or None
    end = (args.get("end") or "").strip() or None
    days = args.get("days") or "all"
    countries = [c for c in (args.get("countries") or "").split(",") if c.strip()]
    try:
        start = pd.Timestamp(start) if start else None
        end = pd.Timestamp(end) if end else None
    except ValueError:
        abort(400, "Dates must look like 2024-01-31.")
    if not (start or end or countries or days != "all"):
        return data, "", ""
    out = data.filter(start, end, countries, days)
    parts = []
    if start or end:
        a = start or data.first_day
        b = end or data.last_day
        if a is not None and b is not None:
            if a.month == 1 and a.day == 1 and b.month == 12 and b.day == 31 and a.year == b.year:
                parts.append(str(a.year))
            else:
                parts.append(f"{fmt_when(a, '%-d %b %Y')} – {fmt_when(b, '%-d %b %Y')}")
    if countries:
        names = [("Not recorded" if c == "??" else country_name(c)) for c in countries]
        parts.append(", ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else ""))
    if days != "all":
        parts.append(days)
    # posters already print their own date range, so their kicker only needs the other filters
    kick = [x for x in parts[1 if (start or end) else 0:]]
    return out, " · ".join(parts), " · ".join(kick)


def _jsonable(spec, data, cls, opts):
    out = []
    for s in cls.params(data):
        s = dict(s)
        s["value"] = cls.p(data, opts, s["key"])
        if isinstance(s["value"], (np.floating, np.integer)):
            s["value"] = s["value"].item()
        out.append(s)
    return out


def day_detail(data, day: pd.Timestamp, opts: Options) -> dict:
    D = data.daily_plus()
    out = {"date": f"{day:%Y-%m-%d}", "label": f"{fmt_when(day, '%A %-d %B %Y')}", "metrics": [], "workouts": [], "night": None,
           "hourly_steps": None, "heart": None, "place": None}
    if len(D):
        idx = D.index
        before = idx[idx < day]
        after = idx[idx > day]
        out["prev"] = f"{before.max():%Y-%m-%d}" if len(before) else None
        out["next"] = f"{after.min():%Y-%m-%d}" if len(after) else None
    if day in D.index:
        row = D.loc[day]
        for k in METRICS:
            if k not in D or pd.isna(row.get(k)):
                continue
            col = D[k].dropna()
            if len(col) < 7:
                continue
            v = float(row[k])
            pct = float((col < v).mean() + 0.5 * (col == v).mean())
            out["metrics"].append({"key": k, "label": METRICS[k][0], "value": M.fmt(k, v, opts), "typical": M.fmt(k, float(col.median()), opts),
                                   "pct": pct, "direction": METRICS[k][3]})
    c = data.country_by_day(pd.DatetimeIndex([day])).iloc[0] if len(data.places) else None
    if isinstance(c, str):
        how = data.places["how"].get(day) if "how" in data.places else None
        out["place"] = {"code": c, "name": country_name(c), "how": how if isinstance(how, str) else "between two days in the same place"}
    night = day - pd.Timedelta(days=1)
    if not data.nights.empty and night in data.nights.index:
        n = data.nights.loc[night]
        segs = []
        if not data.sleep_segments.empty:
            sg = data.sleep_segments[data.sleep_segments.night == night]
            segs = [[round((a - night).total_seconds() / 3600, 3), round((b - night).total_seconds() / 3600, 3), s]
                    for a, b, s in zip(sg.t0, sg.t1, sg.stage)]
        out["night"] = {"onset": M.clock(n.onset_h), "wake": M.clock(n.wake_h), "onset_h": float(n.onset_h), "wake_h": float(n.wake_h),
                        "hours": round(float(n.asleep_h), 2), "segments": segs,
                        "stages": {k: round(float(n[f"{k}_h"]), 2) for k in ("deep", "core", "rem", "awake") if f"{k}_h" in n and pd.notna(n[f"{k}_h"])}}
    if not data.workouts.empty:
        W = data.workouts[data.workouts.date == day]
        for _, w in W.iterrows():
            out["workouts"].append({"type": w.type, "kind": w.kind, "start": f"{fmt_when(pd.Timestamp(w.start), '%-I:%M%p')}".lower(),
                                    "duration": M._dur(w.duration_min) if pd.notna(w.duration_min) else "",
                                    "distance": f"{opts.dist(w.distance_km):.1f} {opts.dist_unit}" if pd.notna(w.distance_km) else "",
                                    "kcal": f"{w.kcal:,.0f} kcal" if pd.notna(w.kcal) else "",
                                    "hr": f"avg {w.avg_hr:.0f} bpm" if pd.notna(w.avg_hr) else ""})
    for key, src, per in (("hourly_steps", data.steps_hourly, 24), ("heart", data.hr_profile, 48)):
        if not src.empty and day in src.index:
            L = data.local_bins(src.loc[[day]], per)
            vals = L.iloc[0].to_numpy(dtype=float)
            out[key] = [None if np.isnan(v) else round(float(v), 1) for v in vals]
    tracks = [t for t in data.tracks if t.date == day]
    out["routes"] = []
    for t in tracks[:4]:
        step = max(1, len(t.lat) // 150)
        la, lo = t.lat[::step], t.lon[::step]
        out["routes"].append({"kind": t.kind, "km": f"{opts.dist(t.distance_km):.1f} {opts.dist_unit}",
                              "pts": [[round(float(a), 5), round(float(b), 5)] for a, b in zip(la, lo)]})
    return out


ASSET_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}


def register(app, job_dir, meta):
    @app.get("/assets/<name>")
    def asset(name):
        """The dashboard's script and styles, read as package resources: this works the same from
        source, a wheel, or a packaged app (where a Mac .app keeps data files apart from the code)."""
        from importlib import resources
        ext = os.path.splitext(name)[1]
        if ext not in ASSET_TYPES or "/" in name or "\\" in name:
            abort(404)
        f = resources.files("healthposters.web").joinpath("static").joinpath(name)
        if not f.is_file():
            abort(404)
        r = make_response(f.read_bytes())
        r.headers["Content-Type"] = ASSET_TYPES[ext]
        r.headers["Cache-Control"] = "no-cache"
        return r

    @app.get("/jobs/<jid>/explore")
    def explore(jid):
        m = meta(jid)
        if m.get("status") != "ready":
            return render_template_string('<p>Still working on this export. <a href="/jobs/{{jid}}">Back</a></p>', jid=jid)
        return render_template_string(EXPLORE, jid=jid, m=m, pw=playwright_ok(), version=__version__)

    @app.get("/jobs/<jid>/api/meta")
    def api_meta(jid):
        m = meta(jid)
        data = load_job_data(jid, job_dir, meta)
        opts = options_for(m)
        cat = catalogue(data)
        for c in cat:
            cls = REGISTRY[c["id"]]
            try:
                c["params"] = _jsonable(None, data, cls, opts) if c["available"] else []
            except Exception:
                c["params"] = []
        cbd = data.country_by_day()
        counts = cbd.fillna("??").value_counts()
        countries = [{"code": k, "name": "Not recorded" if k == "??" else country_name(k), "days": int(v)} for k, v in counts.items()]
        D = data.daily_plus()
        key = "steps" if "steps" in D else (data.available_metrics(1) or [None])[0]
        series = []
        if key:
            s = D[key].dropna()
            series = [[f"{d:%Y-%m-%d}", round(float(v), 1)] for d, v in s.items()]
        years = sorted({int(y) for y in D.index.year}) if len(D) else []
        return jsonify({"name": m.get("name"), "views": cat, "countries": countries, "years": years,
                        "first": f"{D.index.min():%Y-%m-%d}" if len(D) else None, "last": f"{D.index.max():%Y-%m-%d}" if len(D) else None,
                        "overview": {"key": key, "label": METRICS.get(key, (key,))[0] if key else "", "series": series},
                        "summary": data.summary(), "can_export": playwright_ok()[0]})

    @app.get("/jobs/<jid>/api/view/<pid>")
    def api_view(jid, pid):
        if pid not in REGISTRY:
            abort(404)
        m = meta(jid)
        data, scope, kick = apply_filters(load_job_data(jid, job_dir, meta), request.args)
        cls = REGISTRY[pid]
        opts = options_for(m, pid, request.args)
        opts.scope = kick
        ok, why = cls.available(data)
        if not ok:
            return jsonify({"id": pid, "available": False, "reason": why, "scope": scope, "params": [], "pages": []})
        t = time.time()
        try:
            pages = cls.render(data, opts)
        except Exception as e:  # keep the dashboard usable; say what went wrong
            app.logger.exception("view %s failed", pid)
            return jsonify({"id": pid, "available": False, "reason": f"This view couldn’t be drawn for these filters ({type(e).__name__}: {e}).",
                            "scope": scope, "params": [], "pages": []})
        return jsonify({"id": pid, "available": True, "scope": scope, "title": cls.title, "ms": round((time.time() - t) * 1000),
                        "params": _jsonable(None, data, cls, opts), "pages": [{"slug": s, "html": h} for s, h in pages]})

    @app.get("/jobs/<jid>/api/day/<day>")
    def api_day(jid, day):
        try:
            d = pd.Timestamp(day).normalize()
        except ValueError:
            abort(400)
        data = load_job_data(jid, job_dir, meta)
        return jsonify(day_detail(data, d, options_for(meta(jid))))

    @app.get("/jobs/<jid>/api/export/<pid>.<fmt>")
    def api_export(jid, pid, fmt):
        if pid not in REGISTRY or fmt not in ("pdf", "png", "html"):
            abort(404)
        m = meta(jid)
        data, scope, kick = apply_filters(load_job_data(jid, job_dir, meta), request.args)
        opts = options_for(m, pid, request.args, interactive=False)
        opts.scope = kick
        cls = REGISTRY[pid]
        ok, why = cls.available(data)
        if not ok:
            abort(422, why)
        pages = cls.render(data, opts)
        page_i = max(0, min(int(request.args.get("page", 0) or 0), len(pages) - 1))
        slug, frag = pages[page_i]
        out = os.path.join(job_dir(jid), "explore-out", f"{time.time_ns()}")
        os.makedirs(out, exist_ok=True)
        try:
            dpi = max(45, min(int(request.args.get("dpi", 300)), 300))
            files = write([(slug, frag)], out, formats=(fmt,), dpi=dpi)
            name = f"{slug}{'-' + scope.replace(' · ', '-').replace(' ', '') if scope else ''}.{fmt}"
            with open(files[0], "rb") as f:
                blob = f.read()
        finally:
            shutil.rmtree(out, ignore_errors=True)
        import io
        return send_file(io.BytesIO(blob), as_attachment=True, download_name=name,
                         mimetype={"pdf": "application/pdf", "png": "image/png", "html": "text/html"}[fmt])


EXPLORE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Explore · {{ m.get('name','export') }}</title>
<link href="/static/fonts/dmsans.css" rel="stylesheet">
<link rel="stylesheet" href="{{ url_for('asset', name='explore.css') }}?v={{ version }}"></head>
<body data-job="{{ jid }}" data-can-export="{{ 1 if pw[0] else 0 }}">
<header class="top"><a href="/jobs/{{jid}}" class="back">← Posters &amp; settings</a>{% if (m.get('summary') or {}).get('tracks') %}<a href="/jobs/{{jid}}/hikes" class="back">Hikes</a>{% endif %}<b class="name">{{ m.get('name','Your export') }}</b><span class="spacer"></span>
<span class="private" title="Your data is read and shown on this computer and never uploaded"><svg class="lock" width="13" height="13" viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="7" width="10" height="7.5" rx="1.6" fill="currentColor"/><path d="M5.2 7V5.2a2.8 2.8 0 0 1 5.6 0V7" fill="none" stroke="currentColor" stroke-width="1.7"/></svg>On this computer only</span><span id="scope" class="scope" aria-live="polite"></span><button id="reset" class="ghost" type="button">Clear filters</button></header>
<div class="layout">
<nav id="views" class="views" aria-label="Views"></nav>
<main class="main">
  <div class="brush-wrap"><div class="brush-label"><span id="brush-title"></span><span class="muted">drag to pick dates · double-click to clear</span></div><svg id="brush" role="img" aria-label="Timeline: drag to choose a date range"></svg></div>
  <div id="stage" class="stage" aria-live="polite"><div class="loading">Loading…</div></div>
</main>
<aside class="side" aria-label="Filters and settings">
  <section class="panel"><h2>Filter</h2>
    <div class="two"><div><label for="start">From</label><input type="date" id="start"></div><div><label for="end">To</label><input type="date" id="end"></div></div>
    <div id="years" class="chips" role="group" aria-label="Quick ranges"></div>
    <div class="seg" role="radiogroup" aria-label="Days">
      <button type="button" data-days="all" role="radio">All days</button><button type="button" data-days="weekdays" role="radio">Weekdays</button><button type="button" data-days="weekends" role="radio">Weekends</button></div>
    <details id="countries-box"><summary>Places <span id="ccount"></span></summary><div id="countries" class="clist"></div></details>
  </section>
  <section class="panel" id="settings-panel"><h2>Settings for this view</h2><div id="settings"></div></section>
  <section class="panel" id="export-panel"><h2>Take it with you</h2>
    <p class="muted">This view as it is now, with your filters and settings, as an 18×24 in poster.</p>
    <div class="row"><a id="dl-pdf" class="btn" href="#" download>PDF</a><a id="dl-png" class="btn" href="#" download>PNG 300 DPI</a><a id="dl-link" class="btn ghost" href="#">Copy link</a></div>
  </section>
</aside>
</div>
<div id="tip" class="tip" role="tooltip" hidden></div>
<aside id="day" class="day" hidden aria-label="Day details"><div class="day-head"><button id="day-prev" class="ghost" type="button" aria-label="Previous day">‹</button>
<h2 id="day-title"></h2><button id="day-next" class="ghost" type="button" aria-label="Next day">›</button><button id="day-close" class="ghost" type="button" aria-label="Close">✕</button></div><div id="day-body"></div></aside>
<script src="{{ url_for('asset', name='explore.js') }}?v={{ version }}"></script>
</body></html>"""
