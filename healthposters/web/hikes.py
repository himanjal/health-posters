"""The Hikes page: every hiking workout with a route, one hike in detail, or several compared.

Routes (registered by ``register``):
- ``/jobs/<jid>/hikes``                       the page
- ``/jobs/<jid>/api/hikes``                   every hike's summary, plus units
- ``/jobs/<jid>/api/hikes/progress``          how far the first, slow reading of the hikes has got
- ``/jobs/<jid>/api/hikes/<hid>``             one hike with its points
- ``POST /jobs/<jid>/api/hikes/<hid>/name``   rename a hike (and every walk of the same route)
- ``POST /jobs/<jid>/api/hikes/link``         join a recording to the one before, or split a hike at it
"""
from __future__ import annotations

import threading

from flask import abort, jsonify, render_template_string, request

from .. import __version__
from .. import hikes as HK
from .explore import load_job_data


_PROGRESS: dict = {}          # jid -> {"stage", "done", "total"} while the hikes are first read
_PLOCK = threading.Lock()


def _tell(jid, stage, done=0, total=0):
    with _PLOCK:
        _PROGRESS[jid] = {"stage": stage, "done": done, "total": total}


def register(app, job_dir, meta, save_meta):
    def data_for(jid):
        m = meta(jid)
        if m.get("status") not in ("ready", "building"):
            abort(409, "This export is still loading.")
        return m, load_job_data(jid, job_dir, meta)

    def hikes_for(jid, m, data, links=None):
        return HK.build(data, m.get("hike_links") if links is None else links, progress=lambda *a: _tell(jid, *a))

    @app.get("/jobs/<jid>/hikes")
    def hikes_page(jid):
        m = meta(jid)
        return render_template_string(PAGE, jid=jid, m=m, version=__version__)

    @app.get("/jobs/<jid>/api/hikes/progress")
    def api_progress(jid):
        with _PLOCK:
            return jsonify(_PROGRESS.get(jid) or {"stage": "open", "done": 0, "total": 0})

    @app.get("/jobs/<jid>/api/hikes")
    def api_hikes(jid):
        _tell(jid, "open")
        m, data = data_for(jid)
        names = m.get("hike_names") or {}
        hs = hikes_for(jid, m, data)
        reason = None
        if not hs:
            hiking = [t for t in data.tracks if t.kind == "hiking"]
            reason = ("This export was read by an older version of the app, before hikes kept their times. Delete it on the results page and load the export again."
                      if hiking and all(t.t is None for t in hiking) else
                      "No hiking workouts with a GPS route in this export.")
        units = (m.get("options") or {}).get("units") or "imperial"
        return jsonify({"units": units, "hikes": [HK.summary(h, names) for h in hs], "reason": reason, "name": m.get("name", "")})

    @app.get("/jobs/<jid>/api/hikes/<hid>")
    def api_hike(jid, hid):
        m, data = data_for(jid)
        h = next((h for h in hikes_for(jid, m, data) if h["id"] == hid), None)
        if h is None:
            abort(404)
        return jsonify(HK.detail(h, m.get("hike_names") or {}))

    @app.post("/jobs/<jid>/api/hikes/<hid>/name")
    def api_rename(jid, hid):
        m, data = data_for(jid)
        h = next((h for h in hikes_for(jid, m, data) if h["id"] == hid), None)
        if h is None:
            abort(404)
        name = ((request.get_json(silent=True) or {}).get("name") or "").strip()[:80]
        names = dict(m.get("hike_names") or {})
        if name:
            names[h["route"]] = name
        else:
            names.pop(h["route"], None)
        save_meta(jid, hike_names=names)
        return jsonify({"route": h["route"], "name": name or h["default_name"]})

    @app.post("/jobs/<jid>/api/hikes/link")
    def api_link(jid):
        """{rec, action}: "join" a recording to the one before it, "split" a hike at it, or "auto"."""
        m, data = data_for(jid)
        body = request.get_json(silent=True) or {}
        rec, action = str(body.get("rec", "")), body.get("action")
        if action not in ("join", "split", "auto") or not rec.isdigit():
            abort(400)
        links = dict(m.get("hike_links") or {})
        if action == "auto":
            links.pop(rec, None)
        else:
            links[rec] = action
        save_meta(jid, hike_links=links)
        hs = hikes_for(jid, m, data, links)
        h = next((h for h in hs if any(r["id"] == rec for r in h["recs"])), None)
        return jsonify({"id": h["id"] if h else None})


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Hikes · {{ m.get('name','') }}</title>
<link href="/static/fonts/dmsans.css" rel="stylesheet">
<link rel="stylesheet" href="{{ url_for('asset', name='hikes.css') }}?v={{ version }}"></head>
<body data-jid="{{ jid }}">
<div class="top"><div><a class="back" href="/jobs/{{ jid }}">← Posters</a> · <a class="back" href="/jobs/{{ jid }}/explore">Dashboard</a> · <span class="private" title="Your hikes are read and shown on this computer and never uploaded"><svg class="lock" width="13" height="13" viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="7" width="10" height="7.5" rx="1.6" fill="currentColor"/><path d="M5.2 7V5.2a2.8 2.8 0 0 1 5.6 0V7" fill="none" stroke="currentColor" stroke-width="1.7"/></svg>On this computer only</span>
<h1 id="title">Hikes</h1><div class="sub" id="lede">Loading your hikes…</div></div>
<div class="tabs" role="group" aria-label="View" id="tabs"></div></div>
<div class="shell">
<aside aria-label="Your hikes">
  <div class="find">
    <input id="q" type="search" placeholder="Search hikes" aria-label="Search hikes">
    <div class="opts"><div class="chips" id="kinds"></div>
      <select id="sort" aria-label="Sort"><option value="date">Newest</option><option value="dist">Longest</option><option value="up">Most climbing</option><option value="top">Highest</option></select></div>
  </div>
  <div class="list" id="list"></div>
  <div class="listfoot"><span id="selinfo"></span><button id="cmp" disabled>Compare</button></div>
</aside>
<main id="main"><p class="empty">Loading…</p></main>
</div>
<script src="{{ url_for('asset', name='hikes.js') }}?v={{ version }}"></script>
</body></html>"""
