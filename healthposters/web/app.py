"""Local web app: upload an export, preview posters, download PDF/PNG.

Everything runs on your own computer. Uploads and results are kept in
``~/.healthposters/jobs`` until you delete them from the page.
"""
from __future__ import annotations

import io
import json
import os
import pickle
import shutil
import threading
import time
import traceback
import uuid
import zipfile

import pandas as pd

from flask import Flask, Response, abort, jsonify, redirect, render_template_string, request, send_file, url_for

from .. import __version__
from ..geo import _tables, country_name
from ..loaders import load
from ..posters import Options, catalogue, generate
from ..render import playwright_ok, standalone, write

HOME = os.path.expanduser(os.environ.get("HEALTHPOSTERS_HOME", "~/.healthposters"))
JOBS = os.path.join(HOME, "jobs")
STATE: dict[str, dict] = {}
LOCK = threading.Lock()


def _job_dir(jid: str) -> str:
    if not jid.replace("-", "").isalnum():
        abort(404)
    return os.path.join(JOBS, jid)


def _save_meta(jid, **kw):
    with LOCK:
        st = STATE.setdefault(jid, {})
        st.update(kw)
        with open(os.path.join(_job_dir(jid), "meta.json"), "w") as f:
            json.dump({k: v for k, v in st.items() if k != "pages"}, f, default=str)


def _meta(jid):
    if jid in STATE:
        return STATE[jid]
    p = os.path.join(_job_dir(jid), "meta.json")
    if not os.path.exists(p):
        abort(404)
    with open(p) as f:
        STATE[jid] = json.load(f)
    return STATE[jid]


def _parse_lines(text: str, n: int) -> list[tuple]:
    out = []
    for line in (text or "").splitlines():
        parts = [p.strip() for p in line.replace(";", ",").split(",")]
        if len(parts) >= n and all(parts[:n]):
            out.append(tuple(parts[:n]))
    return out


def _opts_from(form) -> dict:
    return {"person": form.get("person", "").strip()[:40], "units": form.get("units", "imperial"),
            "home": (form.get("home") or "").strip().upper()[:2] or None,
            "overrides": [(a, b, c) for a, b, c in _parse_lines(form.get("overrides", ""), 3)],
            "chapters": [(n, a, b) for n, a, b in _parse_lines(form.get("chapters", ""), 3)],
            "events": [(d, l) for d, l in _parse_lines(form.get("events", ""), 2)]}


def _build(jid):
    """(Re)generate poster HTML from the parsed data and the job's options."""
    d = _job_dir(jid)
    with open(os.path.join(d, "data.pkl"), "rb") as f:
        data = pickle.load(f)
    o = _meta(jid)["options"]
    extra = None
    tl = os.path.join(d, "timeline.pkl")
    if os.path.exists(tl):
        extra = pd.read_pickle(tl)
    data = data.with_places(o.get("home"), o.get("overrides"), extra)
    opts = Options(units=o.get("units", "imperial"), person=o.get("person", ""), chapters=o.get("chapters", []),
                   events=[tuple(e) for e in o.get("events", [])])
    pages = generate(data, opts)
    out = os.path.join(d, "out")
    shutil.rmtree(out, ignore_errors=True)
    write(pages, out, formats=("html",))
    gaps = sorted(data.place_gaps(), key=lambda g: g["start"], reverse=True)
    _save_meta(jid, status="ready", posters=[p[0] for p in pages], catalogue=catalogue(data), summary=data.summary(),
               gaps=gaps, built=time.time())


def _run(jid, path):
    def progress(msg, frac=None):
        _save_meta(jid, status="loading", message=msg, progress=frac)
    try:
        progress("Reading your export", 0.01)
        data = load(path, progress=progress)
        with open(os.path.join(_job_dir(jid), "data.pkl"), "wb") as f:
            pickle.dump(data, f)
        _save_meta(jid, message="Drawing posters", progress=0.97)
        _build(jid)
    except Exception as e:  # show the error on the page
        _save_meta(jid, status="error", message=f"{type(e).__name__}: {e}", trace=traceback.format_exc())


def create_app() -> Flask:
    app = Flask(__name__)
    app.jinja_env.filters["country_name"] = country_name
    app.config["MAX_CONTENT_LENGTH"] = None
    os.makedirs(JOBS, exist_ok=True)
    from . import explore
    explore.register(app, _job_dir, _meta)
    countries = sorted({c for c in _tables()[0].values() if c}, key=country_name)

    @app.get("/")
    def index():
        jobs = []
        for jid in sorted(os.listdir(JOBS), key=lambda j: -os.path.getmtime(os.path.join(JOBS, j))):
            try:
                jobs.append((jid, _meta(jid)))
            except Exception:
                continue
        return render_template_string(INDEX, jobs=jobs, countries=countries, country_name=country_name,
                                      pw=playwright_ok(), version=__version__)

    @app.post("/jobs")
    def new_job():
        jid = uuid.uuid4().hex[:12]
        d = _job_dir(jid)
        os.makedirs(d)
        f = request.files.get("export")
        local = (request.form.get("path") or "").strip()
        if f and f.filename:
            path = os.path.join(d, "upload" + (".zip" if f.filename.lower().endswith(".zip") else os.path.splitext(f.filename)[1]))
            f.save(path)
            name = f.filename
        elif request.form.get("sample"):
            from ..demo import make_demo
            path = make_demo(os.path.join(d, "sample-export.zip"))
            name = "Sample data (Alex, made up)"
        elif local and os.path.exists(os.path.expanduser(local)):
            path = os.path.expanduser(local)
            name = os.path.basename(path.rstrip("/"))
        else:
            shutil.rmtree(d)
            return redirect(url_for("index", error="Choose an export file, or give the path to one on this computer."))
        _save_meta(jid, status="loading", message="Starting", progress=0, name=name, created=time.time(), options=_opts_from(request.form))
        threading.Thread(target=_run, args=(jid, path), daemon=True).start()
        return redirect(url_for("job", jid=jid))

    @app.get("/jobs/<jid>")
    def job(jid):
        return render_template_string(JOB, jid=jid, m=_meta(jid), countries=countries, country_name=country_name,
                                      pw=playwright_ok(), version=__version__)

    @app.get("/jobs/<jid>/status")
    def status(jid):
        m = _meta(jid)
        return jsonify({k: m.get(k) for k in ("status", "message", "progress")})

    @app.post("/jobs/<jid>/options")
    def options(jid):
        _save_meta(jid, options=_opts_from(request.form), status="building")
        try:
            _build(jid)
        except Exception as e:
            _save_meta(jid, status="error", message=f"{type(e).__name__}: {e}", trace=traceback.format_exc())
        return redirect(url_for("job", jid=jid))

    @app.post("/jobs/<jid>/timeline")
    def timeline(jid):
        from ..loaders.timeline import load_timeline
        d = _job_dir(jid)
        f = request.files.get("timeline")
        if not f or not f.filename:
            return redirect(url_for("job", jid=jid))
        p = os.path.join(d, "timeline" + os.path.splitext(f.filename)[1].lower())
        f.save(p)
        try:
            tl = load_timeline(p)
            tl.to_pickle(os.path.join(d, "timeline.pkl"))
            _save_meta(jid, timeline_days=len(tl), timeline_error=None)
            _build(jid)
        except Exception as e:
            _save_meta(jid, timeline_error=f"{e}")
        finally:
            os.remove(p)
        return redirect(url_for("job", jid=jid))

    @app.get("/jobs/<jid>/poster/<slug>.html")
    def poster_html(jid, slug):
        p = os.path.join(_job_dir(jid), "out", f"{os.path.basename(slug)}.html")
        if not os.path.exists(p):
            abort(404)
        return send_file(p)

    def _render(jid, slugs, fmt, dpi):
        d = _job_dir(jid)
        out = os.path.join(d, f"render-{fmt}-{dpi}")
        pages = []
        for s in slugs:
            target = os.path.join(out, f"{s}.{fmt}")
            if os.path.exists(target) and os.path.getmtime(target) > _meta(jid).get("built", 0):
                continue
            with open(os.path.join(d, "out", f"{s}.html"), encoding="utf-8") as f:
                html = f.read()
            frag = html.split("<body>", 1)[1].rsplit("</body>", 1)[0]
            pages.append((s, frag))
        if pages:
            write(pages, out, formats=(fmt,), dpi=dpi)
        return out

    @app.get("/jobs/<jid>/file/<slug>.<fmt>")
    def poster_file(jid, slug, fmt):
        if fmt not in ("pdf", "png"):
            abort(404)
        slug = os.path.basename(slug)
        dpi = int(request.args.get("dpi", 150))
        out = _render(jid, [slug], fmt, max(45, min(dpi, 300)))
        return send_file(os.path.join(out, f"{slug}.{fmt}"), as_attachment=True, download_name=f"{slug}.{fmt}")

    @app.get("/jobs/<jid>/all.zip")
    def all_zip(jid):
        m = _meta(jid)
        dpi = max(45, min(int(request.args.get("dpi", 150)), 300))
        slugs = m.get("posters", [])
        pdf = _render(jid, slugs, "pdf", 0)
        png = _render(jid, slugs, "png", dpi)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for s in slugs:
                z.write(os.path.join(pdf, f"{s}.pdf"), f"pdf/{s}.pdf")
                z.write(os.path.join(png, f"{s}.png"), f"png/{s}.png")
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name="health-posters.zip", mimetype="application/zip")

    @app.post("/jobs/<jid>/delete")
    def delete(jid):
        explore.forget(jid)
        shutil.rmtree(_job_dir(jid), ignore_errors=True)
        STATE.pop(jid, None)
        return redirect(url_for("index"))

    return app


BASE_CSS = """
:root{--bg:#F4F0E8;--ink:#1F2A26;--sub:#5E6660;--line:#DCD5C6;--acc:#D2572B;--panel:#FFFFFF}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 'DM Sans',system-ui,sans-serif}
.w{max-width:1180px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:40px;line-height:1.05;margin:0 0 6px;letter-spacing:-.02em}h2{font-size:20px;margin:28px 0 10px}
.sub{color:var(--sub);margin:0 0 20px}.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:18px}
label{display:block;font-size:14px;font-weight:600;margin:14px 0 4px}small{color:var(--sub);font-weight:400}
input[type=text],select,textarea{width:100%;font:inherit;font-size:16px;padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:#fff;color:var(--ink)}
textarea{min-height:76px;font-family:ui-monospace,monospace;font-size:14px}
button,.btn{display:inline-flex;align-items:center;gap:6px;min-height:44px;padding:0 18px;border-radius:8px;border:0;background:var(--ink);color:#fff;font:inherit;font-weight:600;cursor:pointer;text-decoration:none}
.btn.alt{background:#fff;color:var(--ink);border:1px solid var(--line)}.btn.acc{background:var(--acc)}
button:focus-visible,.btn:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:3px solid var(--acc);outline-offset:2px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:18px}
.tile{display:flex;flex-direction:column;gap:8px}.thumb{width:100%;aspect-ratio:816/1088;border-radius:8px;overflow:hidden;border:1px solid var(--line);background:#fff;position:relative}
.thumb iframe{position:absolute;left:0;top:0;width:816px;height:1088px;border:0;transform-origin:0 0;pointer-events:none}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.muted{color:var(--sub);font-size:14px}
.bar{height:10px;border-radius:5px;background:var(--line);overflow:hidden}.bar i{display:block;height:100%;background:var(--acc);width:0;transition:width .4s}
.two{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:18px}@media(max-width:800px){.two{grid-template-columns:1fr}}
.warn{background:#FFF4E5;border:1px solid #F0C27B;border-radius:8px;padding:10px 12px;font-size:14px}
ul.clean{list-style:none;padding:0;margin:0}ul.clean li{padding:6px 0;border-bottom:1px solid var(--line);font-size:14px}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
"""

OPTIONS_FORM = """
<label for="person">Name on the posters <small>(optional)</small></label>
<input type="text" id="person" name="person" value="{{ o.get('person','') }}" placeholder="e.g. Alex">
<label for="units">Units</label>
<select id="units" name="units"><option value="imperial" {{ 'selected' if o.get('units','imperial')=='imperial' }}>Miles and feet</option><option value="metric" {{ 'selected' if o.get('units')=='metric' }}>Kilometres and metres</option></select>
<label for="home">Home country <small>(fills days with no recorded location)</small></label>
<select id="home" name="home"><option value="">Don’t fill</option>{% for c in countries %}<option value="{{c}}" {{ 'selected' if o.get('home')==c }}>{{ country_name(c) }}</option>{% endfor %}</select>
<label for="overrides">Trips to add by hand <small>one per line: start, end, country code</small></label>
<textarea id="overrides" name="overrides" placeholder="2018-12-27, 2019-01-14, IN">{% for a,b,c in o.get('overrides',[]) %}{{a}}, {{b}}, {{c}}
{% endfor %}</textarea>
<label for="chapters">Chapters to compare <small>one per line: name, start, end (default: last 3 years)</small></label>
<textarea id="chapters" name="chapters" placeholder="Old job, 2021-01-01, 2024-02-29&#10;Travelling, 2024-03-01, 2026-08-31">{% for n,a,b in o.get('chapters',[]) %}{{n}}, {{a}}, {{b}}
{% endfor %}</textarea>
<label for="events">Moments to label on timelines <small>one per line: date, label</small></label>
<textarea id="events" name="events" placeholder="2024-01-15, Left my job&#10;2026-09-14, Moved to NYC">{% for d,l in o.get('events',[]) %}{{d}}, {{l}}
{% endfor %}</textarea>
"""

INDEX = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Health posters</title>
<link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;600;700&display=swap" rel="stylesheet"><style>""" + BASE_CSS + """</style></head><body><div class="w">
<h1>Health posters</h1><p class="sub">Turn an Apple Health or Garmin export into print-ready infographic posters. Everything stays on this computer.</p>
{% if request.args.get('error') %}<p class="warn">{{ request.args.get('error') }}</p>{% endif %}
{% if not pw[0] %}<p class="warn">Previews work, but PDF and PNG downloads need Playwright: <code>pip install playwright &amp;&amp; playwright install chromium</code></p>{% endif %}
<form class="card two" method="post" action="/jobs" enctype="multipart/form-data">
<div><h2 style="margin-top:0">1 · Your export</h2>
<label for="export">Export file <small>Apple: export.zip from the Health app · Garmin: the zip from “Export Your Data”</small></label>
<input type="file" id="export" name="export" accept=".zip,.xml">
<label for="path">…or the path to it on this computer <small>(faster for multi-GB exports)</small></label>
<input type="text" id="path" name="path" placeholder="~/Downloads/export.zip">
<p class="muted">How to export: on iPhone, Health → your picture → Export All Health Data. On Garmin, account.garmin.com → Data Management → Export Your Data.</p>
<div class="row"><button type="submit" class="acc">Make my posters</button><button type="submit" name="sample" value="1" class="btn alt" formnovalidate>Try it with sample data</button></div></div>
<div><h2 style="margin-top:0">2 · Options <small>(change later)</small></h2>{% set o = {} %}""" + OPTIONS_FORM + """</div></form>
{% if jobs %}<h2>Earlier exports</h2><ul class="clean">{% for jid,m in jobs %}<li><a href="/jobs/{{jid}}">{{ m.get('name','export') }}</a> · {{ m.get('status') }} · {{ (m.get('summary') or {}).get('first_day','') }} – {{ (m.get('summary') or {}).get('last_day','') }}</li>{% endfor %}</ul>{% endif %}
<p class="muted">v{{version}}</p></div></body></html>"""

JOB = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Your posters</title>
<link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;600;700&display=swap" rel="stylesheet"><style>""" + BASE_CSS + """</style></head><body><div class="w">
<p><a href="/">← All exports</a></p><h1>{{ m.get('name','Your export') }}</h1>
{% if m.status in ('loading','building') %}
<div class="card"><p id="msg">{{ m.message }}</p><div class="bar"><i id="bar"></i></div><p class="muted">Big Apple exports take a minute or two.</p></div>
<script>{const t=setInterval(async()=>{try{const r=await fetch('/jobs/{{jid}}/status');const s=await r.json();document.getElementById('msg').textContent=s.message||'';document.getElementById('bar').style.width=((s.progress||0)*100)+'%';if(s.status!=='loading'&&s.status!=='building'){clearInterval(t);location.reload()}}catch(e){}},1200)}</script>
{% elif m.status == 'error' %}
<div class="warn"><b>Something went wrong.</b> {{ m.message }}</div><details><summary>Details</summary><pre style="white-space:pre-wrap;font-size:12px">{{ m.trace }}</pre></details>
{% else %}
{% set s = m.summary %}
<p class="sub">{{ s.days }} days · {{ s.first_day }} – {{ s.last_day }} · {{ s.nights }} nights of sleep · {{ s.countries }} countries · {{ s.tracks }} GPS activities · from {{ s.source|title }}</p>
{% if not pw[0] %}<p class="warn">PDF and PNG downloads need Playwright: <code>pip install playwright &amp;&amp; playwright install chromium</code></p>{% endif %}
<div class="card" style="display:flex;gap:16px;align-items:center;flex-wrap:wrap;margin-bottom:18px;background:var(--ink);color:#fff;border:0">
<div style="flex:1;min-width:260px"><b style="font-size:20px">Explore your data</b><br><span style="opacity:.8">Every poster as a live dashboard: filter by dates, places and weekdays, tune each view, hover for details and click any day to see everything recorded on it.</span></div>
<a class="btn acc" href="/jobs/{{jid}}/explore">Open the dashboard →</a></div>
<div class="row" style="margin-bottom:18px"><a class="btn alt" href="/jobs/{{jid}}/all.zip?dpi=150">Download all (PDF + PNG)</a><a class="btn alt" href="/jobs/{{jid}}/all.zip?dpi=300">Download all, print quality (300 DPI)</a></div>
<div class="grid">{% for p in m.posters %}<div class="tile"><a class="thumb" href="/jobs/{{jid}}/poster/{{p}}.html" target="_blank" aria-label="Open {{p}} full size"><iframe src="/jobs/{{jid}}/poster/{{p}}.html" title="{{p}}" loading="lazy" tabindex="-1"></iframe></a>
<div class="row"><b style="flex:1">{{ p.replace('-',' ')|capitalize }}</b><a class="btn alt" href="/jobs/{{jid}}/file/{{p}}.pdf">PDF</a><a class="btn alt" href="/jobs/{{jid}}/file/{{p}}.png?dpi=300">PNG</a></div></div>{% endfor %}</div>
{% set skipped = m.catalogue|selectattr('available','equalto',false)|list %}
{% if skipped %}<h2>Not made from this export</h2><ul class="clean">{% for c in skipped %}<li><b>{{ c.title }}</b>: {{ c.reason }}</li>{% endfor %}</ul>{% endif %}
{% if m.gaps %}<h2>Stretches with no recorded location</h2>
<p class="muted">Your export has no location clue for these days. Some are counted as your home country, or as the country recorded on both sides of the gap; others aren’t counted anywhere. If any was a trip, add it under “Trips to add by hand” below (start, end, country code) and redraw.</p>
<div style="overflow-x:auto"><table style="border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums">
<thead><tr style="text-align:left;color:var(--sub)"><th style="padding:6px 8px">From</th><th style="padding:6px 8px">To</th><th style="padding:6px 8px;text-align:right">Days</th><th style="padding:6px 8px">Between</th><th style="padding:6px 8px">Now counted as</th><th style="padding:6px 8px">Clues from those days</th><th style="padding:6px 8px">Copy as a trip</th></tr></thead><tbody>
{% for g in m.gaps[:60] %}<tr style="border-top:1px solid var(--line)"><td style="padding:6px 8px">{{ g.start }}</td><td style="padding:6px 8px">{{ g.end }}</td><td style="padding:6px 8px;text-align:right">{{ g.days }}</td>
<td style="padding:6px 8px">{{ country_name(g.before) if g.before else '—' }} → {{ country_name(g.after) if g.after else '—' }}</td>
<td style="padding:6px 8px">{% if not g.filled_as %}Not recorded{% elif g.basis == 'home' %}{{ country_name(g.filled_as) }} (home){% else %}{{ country_name(g.filled_as) }} (same on both sides){% endif %}</td>
<td style="padding:6px 8px">{% if g.clock %}{{ g.clock.label or '' }}{% if g.clock.away %} <b>· not {{ country_name(g.before) if g.before else '' }}{% if g.after and g.after != g.before %}{{ ' or ' if g.before else '' }}{{ country_name(g.after) }}{% endif %}</b>{% endif %}{% if g.clock.guess %}<br><span class="muted">like {{ g.clock.guess|map('country_name')|join(', ') }}</span>{% endif %}{% else %}<span class="muted">—</span>{% endif %}</td>
<td style="padding:6px 8px"><code>{{ g.start }}, {{ g.end }}, {{ g.clock.guess[0] if g.clock and g.clock.away and g.clock.guess|length == 1 else '??' }}</code></td></tr>{% endfor %}</tbody></table></div>
{% if m.gaps|length > 60 %}<p class="muted">Showing the 60 most recent of {{ m.gaps|length }}.</p>{% endif %}{% endif %}
<h2>Fill gaps from Google Maps Timeline</h2>
<form class="card" method="post" action="/jobs/{{jid}}/timeline" enctype="multipart/form-data">
<p class="muted" style="margin-top:0">Health exports don’t keep a location history; Google Maps does, if Timeline was on. On your phone: Google Maps → your picture → Your Timeline → ⋮ → Export Timeline data. Or use Google Takeout → Location History. Only days your export can’t place are filled.</p>
{% if m.timeline_days %}<p><b>Using Google Timeline:</b> {{ m.timeline_days }} days with a location.</p>{% endif %}
{% if m.timeline_error %}<p class="warn">{{ m.timeline_error }}</p>{% endif %}
<label for="timeline">Timeline.json, or the Takeout zip</label><input type="file" id="timeline" name="timeline" accept=".json,.zip">
<p><button type="submit">Add locations</button></p></form>
{% if s.notes %}<h2>Notes about your data</h2><ul class="clean">{% for n in s.notes %}<li>{{ n }}</li>{% endfor %}</ul>{% endif %}
<h2>Change options</h2><form class="card" method="post" action="/jobs/{{jid}}/options">{% set o = m.options %}""" + OPTIONS_FORM + """<p><button type="submit">Redraw posters</button></p></form>
{% endif %}
<form method="post" action="/jobs/{{jid}}/delete" style="margin-top:28px"><button class="btn alt" type="submit">Delete this export and its posters</button></form>
<script>{const fit=()=>document.querySelectorAll('.thumb').forEach(t=>{const f=t.querySelector('iframe');if(f)f.style.transform='scale('+(t.clientWidth/816)+')'});addEventListener('resize',fit);fit()}</script>
</div></body></html>"""


def main(host="127.0.0.1", port=8765, open_browser=True):
    app = create_app()
    if open_browser:
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(f"http://{host}:{port}")).start()
    print(f"Health posters running at http://{host}:{port}  (Ctrl+C to stop)")
    app.run(host=host, port=port, threaded=True, debug=False)
