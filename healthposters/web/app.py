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
    return {"person": form.get("person", "").strip()[:40], "units": form.get("units") if form.get("units") in ("imperial", "metric") else None,
            "home": (form.get("home") or "").strip().upper()[:2] or None,
            "overrides": [(a, b, c) for a, b, c in _parse_lines(form.get("overrides", ""), 3)],
            "chapters": [(n, a, b) for n, a, b in _parse_lines(form.get("chapters", ""), 3)],
            "events": [(d, l) for d, l in _parse_lines(form.get("events", ""), 2)]}


def _safe_rel(name: str) -> str:
    """A dropped file's relative path (folder drops keep theirs), made safe to write under the job folder."""
    from werkzeug.utils import secure_filename
    parts = [secure_filename(p) or "_" for p in name.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    return os.path.join(*parts) if parts else "upload"


def _save_upload(files, d) -> tuple[str, str]:
    """Save what was dropped: one file (a zip or export.xml) or many (an unzipped export, a folder,
    or export.xml with its route files). Returns (path to load, name to show)."""
    if len(files) == 1:
        f = files[0]
        ext = ".zip" if f.filename.lower().endswith(".zip") else os.path.splitext(f.filename)[1].lower()
        if ext not in (".zip", ".xml"):
            raise ValueError("That doesn't look like a health export: drop export.zip from the Health app, or Garmin's zip.")
        path = os.path.join(d, "upload" + ext)
        f.save(path)
        return path, os.path.basename(f.filename)
    root = os.path.join(d, "upload")
    for f in files:
        dest = os.path.join(root, _safe_rel(f.filename))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        f.save(dest)
    tops = {f.filename.replace("\\", "/").split("/")[0] for f in files}
    name = tops.pop() if len(tops) == 1 and any("/" in f.filename for f in files) else f"{len(files)} files"
    xml = None
    for dirpath, _, names in os.walk(root):
        for n in names:
            if n.lower() == "export.xml" and (xml is None or len(dirpath) < len(os.path.dirname(xml))):
                xml = os.path.join(dirpath, n)
    if xml:
        base = os.path.dirname(xml)
        routes = os.path.join(base, "workout-routes")
        for dirpath, _, names in os.walk(root):        # route files dropped loose next to export.xml
            for n in names:
                if n.lower().endswith(".gpx") and not os.path.abspath(dirpath).startswith(os.path.abspath(routes)):
                    os.makedirs(routes, exist_ok=True)
                    shutil.move(os.path.join(dirpath, n), os.path.join(routes, n))
        return base, name
    zips = [f for f in files if f.filename.lower().endswith(".zip")]
    if len(zips) == 1 and len(files) == 1:
        return os.path.join(root, _safe_rel(zips[0].filename)), name
    return root, name                                  # e.g. an unzipped Garmin export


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
    opts = Options(units=o.get("units") or "imperial", person=o.get("person", ""), chapters=o.get("chapters", []),
                   events=[tuple(e) for e in o.get("events", [])])
    pages = generate(data, opts)
    out = os.path.join(d, "out")
    shutil.rmtree(out, ignore_errors=True)
    write(pages, out, formats=("html",))
    gaps = sorted(data.place_gaps(), key=lambda g: g["start"], reverse=True)
    _save_meta(jid, status="ready", posters=[p[0] for p in pages], catalogue=catalogue(data), summary=data.summary(),
               gaps=gaps, built=time.time())


IMPERIAL = {"US", "GB", "LR", "MM"}       # where distances are usually in miles


def _guess_settings(data, o: dict) -> list[str]:
    """Fill in what the home page no longer asks: home country (where most recorded days were)
    and units (miles there, kilometres elsewhere). Changes ``o`` and returns the keys it guessed."""
    out = []
    if not o.get("home"):
        c = data.places.country.dropna() if not data.places.empty and "country" in data.places else pd.Series(dtype=object)
        if len(c):
            o["home"] = str(c.value_counts().index[0])
            out.append("home")
    if o.get("units") not in ("imperial", "metric"):
        o["units"] = "imperial" if (o.get("home") or "US") in IMPERIAL else "metric"
        out.append("units")
    return out


def _run(jid, path):
    def progress(msg, frac=None):
        _save_meta(jid, status="loading", message=msg, progress=frac)
    try:
        progress("Reading your export", 0.01)
        data = load(path, progress=progress)
        with open(os.path.join(_job_dir(jid), "data.pkl"), "wb") as f:
            pickle.dump(data, f)
        o = dict(_meta(jid).get("options") or {})
        guessed = _guess_settings(data, o)
        if guessed:
            _save_meta(jid, options=o, guessed=guessed)
        _save_meta(jid, message="Drawing posters", progress=0.97)
        _build(jid)
    except Exception as e:  # show the error on the page
        _save_meta(jid, status="error", message=f"{type(e).__name__}: {e}", trace=traceback.format_exc())


def _strip() -> list:
    """The sample year of steps drawn in the home page's drop zone (made by packaging/make_home_art.py)."""
    try:
        with open(os.path.join(os.path.dirname(__file__), "static", "home", "strip.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def create_app() -> Flask:
    app = Flask(__name__)
    app.jinja_env.filters["country_name"] = country_name
    app.config["MAX_CONTENT_LENGTH"] = None

    @app.after_request
    def _stamp(resp):                # lets a newly opened app tell whether this server is the same version
        resp.headers["X-Health-Posters"] = __version__
        return resp
    os.makedirs(JOBS, exist_ok=True)
    from . import explore
    explore.register(app, _job_dir, _meta)
    from . import hikes as hikes_page
    hikes_page.register(app, _job_dir, _meta, _save_meta)
    countries = sorted({c for c in _tables()[0].values() if c}, key=country_name)

    @app.get("/")
    def index():
        jobs = []
        for jid in sorted(os.listdir(JOBS), key=lambda j: -os.path.getmtime(os.path.join(JOBS, j))):
            try:
                jobs.append((jid, _meta(jid)))
            except Exception:
                continue
        from .. import updates
        updates.check()
        from ..posters import REGISTRY
        return render_template_string(INDEX, jobs=jobs, countries=countries, country_name=country_name, strip=_strip(), n_posters=len(REGISTRY),
                                      pw=playwright_ok(), version=updates._current(), update=updates.result())

    @app.get("/api/update")
    def update_status():
        from .. import updates
        return jsonify(updates.status())

    @app.post("/jobs")
    def new_job():
        files = [f for f in request.files.getlist("export") if f and f.filename]
        sample = bool(request.form.get("sample"))
        form = request.form.to_dict()
        if sample:
            form.setdefault("person", "Alex")
            form["person"] = form["person"].strip() or "Alex"
            form["home"] = (form.get("home") or "").strip() or "US"
        elif not files:
            return redirect(url_for("index", error="Drop your export (the zip, or the unzipped folder) onto the page first."))
        jid = uuid.uuid4().hex[:12]
        d = _job_dir(jid)
        os.makedirs(d)
        try:
            if sample:
                from ..demo import make_demo
                path = make_demo(os.path.join(d, "sample-export.zip"))
                name = "Sample data (Alex, made up)"
            else:
                path, name = _save_upload(files, d)
        except ValueError as e:
            shutil.rmtree(d, ignore_errors=True)
            return redirect(url_for("index", error=str(e)))
        _save_meta(jid, status="loading", message="Starting", progress=0, name=name, created=time.time(), options=_opts_from(form))
        threading.Thread(target=_run, args=(jid, path), daemon=True).start()
        return redirect(url_for("job", jid=jid))

    @app.get("/jobs/<jid>")
    def job(jid):
        return render_template_string(JOB, jid=jid, m=_meta(jid), countries=countries, country_name=country_name, strip=_strip(),
                                      pw=playwright_ok(), version=__version__)

    @app.get("/jobs/<jid>/status")
    def status(jid):
        m = _meta(jid)
        return jsonify({k: m.get(k) for k in ("status", "message", "progress")})

    @app.post("/jobs/<jid>/options")
    def options(jid):
        new = _opts_from(request.form)
        old = _meta(jid).get("options") or {}
        new["person"] = new["person"] or old.get("person", "")     # name and home are required: keep them if left blank
        new["home"] = new["home"] or old.get("home")
        _save_meta(jid, options=new, status="building")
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
[hidden]{display:none!important}   /* a class that sets display (.note, .card) must not undo the hidden attribute */
.drop{border:2px dashed var(--line);border-radius:14px;padding:28px 18px;text-align:center;cursor:pointer;display:flex;flex-direction:column;gap:6px;align-items:center;margin:8px 0 12px;transition:border-color .15s,background .15s}
.drop:hover,.drop:focus-visible,.drop.over{border-color:var(--acc);background:rgba(210,87,43,.06);outline:none}
.drop.has{border-style:solid;border-color:var(--ink)}.drop.need{border-color:#c0392b}
.drop .drop-ico{font-size:28px;line-height:1;opacity:.6}.drop b{font-size:17px}.drop .bar{width:100%;margin-top:8px}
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
.loading svg{display:block;width:100%;height:84px}
.bar{height:10px;border-radius:5px;background:var(--line);overflow:hidden}.bar i{display:block;height:100%;background:var(--acc);width:0;transition:width .4s}
.two{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:18px}@media(max-width:800px){.two{grid-template-columns:1fr}}
.warn{background:#FFF4E5;border:1px solid #F0C27B;border-radius:8px;padding:10px 12px;font-size:14px}
ul.clean{list-style:none;padding:0;margin:0}ul.clean li{padding:6px 0;border-bottom:1px solid var(--line);font-size:14px}
.private{display:inline-flex;align-items:center;gap:6px;font-size:13.5px;font-weight:600;color:#2F6B55}.private .lock{flex:none}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
"""

HOME_CSS = """
.home{max-width:1180px;padding-top:56px}
.hero{display:grid;grid-template-columns:minmax(0,460px) minmax(0,1fr);gap:40px;align-items:center}
@media(max-width:980px){.hero{grid-template-columns:1fr}.fan{display:none}}
.pill{display:inline-flex;align-items:center;gap:7px;font-size:13px;font-weight:600;color:#2F6B55;background:#E2EBE4;padding:4px 12px;border-radius:20px}
.pill i{width:7px;height:7px;border-radius:50%;background:#2F6B55}.pill .lock,.private .lock{width:13px;height:13px;flex:none}
.promise{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin-top:34px;padding:22px;border-radius:14px;background:#E2EBE4;color:#1F3D33}
@media(max-width:800px){.promise{grid-template-columns:1fr}}
.promise h2{grid-column:1/-1;margin:0 0 2px;font-size:20px;display:flex;align-items:center;gap:8px}.promise h2 .lock{width:18px;height:18px}
.promise div b{display:block;font-size:15px;margin-bottom:3px}.promise div{font-size:14px;line-height:1.45;color:#35554A}
.promise code{font-size:12.5px;background:rgba(255,255,255,.6);padding:1px 5px;border-radius:4px}
.home h1{font-size:60px;letter-spacing:-.04em;margin:16px 0 10px;line-height:1}
.lede{font-size:18px;color:var(--sub);margin:0 0 22px;line-height:1.45}
.drop.strip{padding:0;overflow:hidden;gap:0;background:#FBF8F2;border:1.5px dashed #CFC6B4;margin:0 0 14px}
.drop-in{padding:24px 18px 24px;display:flex;flex-direction:column;gap:4px;align-items:center;width:100%}
.drop-ic{width:96px;height:84px;margin-bottom:6px;transition:transform .25s}
.drop-arrow{transition:transform .25s}.drop:hover .drop-ic,.drop.over .drop-ic{transform:translateY(-3px) rotate(-2deg)}
.drop:hover .drop-arrow,.drop.over .drop-arrow{transform:translateY(4px)}
.drop-btn{margin-top:12px;min-height:40px;padding:0 20px;background:#fff;color:var(--ink);border:1.5px solid var(--ink);pointer-events:none}
.drop:hover .drop-btn{background:var(--ink);color:#fff}.drop.has .drop-btn{background:#fff;color:var(--ink)}
.drop-bar{width:min(320px,90%);margin-top:14px}.drop.busy .drop-btn{display:none}
@media(prefers-reduced-motion:reduce){.drop-ic,.drop-arrow{transition:none}}
.drop.over{border:2px solid var(--acc);background:#FCF1EA}.drop.over b{color:var(--acc)}
.drop.has{border-style:solid;border-color:var(--ink)}.drop.busy{border-style:solid;border-color:var(--line);cursor:progress}
.for{display:flex;align-items:center;gap:10px;font-size:15px;font-weight:400;color:var(--sub);margin:0 0 16px}
.for input[type=text]{width:auto;flex:0 1 220px;padding:8px 12px;font-size:15px;background:#FBF8F2}
.go{gap:14px}.link{background:none;color:var(--acc);padding:0 4px;min-height:44px}.link:hover{text-decoration:underline}
.how{margin-top:16px;font-size:14px;color:var(--sub)}.how summary{cursor:pointer;width:max-content}.how p{margin:8px 0}
.fan .table{position:relative;height:440px;margin-left:10px}
.fan img{position:absolute;width:215px;border-radius:4px;box-shadow:0 18px 40px rgba(31,42,38,.18),0 2px 6px rgba(31,42,38,.12);background:#fff;transition:transform .25s}
.fan img:hover{z-index:5!important;transform:rotate(0) scale(1.06)!important}
.tags{display:flex;gap:8px;justify-content:center;flex-wrap:wrap;font-size:12.5px;color:var(--sub)}
.tags span{border:1px solid var(--line);background:#FBF8F2;border-radius:12px;padding:3px 10px}
.exports li{display:flex;justify-content:space-between;gap:12px}
.note{display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:12px 16px}
.foot{font-size:12.5px;color:#9a948a;text-align:center;margin-top:40px}
"""

# A year of daily steps as coloured bars; ``frac`` of them drawn, the rest a faint baseline (a loading bar).
STRIP_JS = r"""
function drawStrip(svg, D, frac){
  if(!svg||!D.length)return; const W=600,H=84,n=D.length,cw=W/n,mx=Math.max(...D.map(d=>d[0])),upto=Math.round(n*Math.max(0,Math.min(1,frac)));
  svg.innerHTML=D.map((d,i)=>{const h=i<upto?Math.min(d[0]/mx,1)*(H-12)+3:2;
    return `<rect x="${(i*cw).toFixed(2)}" y="${(H-h).toFixed(1)}" width="${(cw*.78).toFixed(2)}" height="${h.toFixed(1)}" fill="${i<upto?d[1]:'#DCD5C6'}"/>`}).join('')}
"""

OPTIONS_FORM = """
<label for="person">Name on the posters</label>
<input type="text" id="person" name="person" value="{{ o.get('person','') }}" placeholder="e.g. Alex" required maxlength="40">
<label for="units">Units</label>
<select id="units" name="units"><option value="imperial" {{ 'selected' if o.get('units','imperial')=='imperial' }}>Miles and feet</option><option value="metric" {{ 'selected' if o.get('units')=='metric' }}>Kilometres and metres</option></select>
<label for="home">Home country <small>(fills days with no recorded location)</small></label>
<select id="home" name="home" required><option value="" disabled {{ '' if o.get('home') else 'selected' }}>Choose your home country</option>{% for c in countries %}<option value="{{c}}" {{ 'selected' if o.get('home')==c }}>{{ country_name(c) }}</option>{% endfor %}</select>
<p class="muted" style="margin:14px 0 0">Optional:</p>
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

INDEX = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Health Posters</title>
<link href="/static/fonts/dmsans.css" rel="stylesheet"><style>""" + BASE_CSS + HOME_CSS + """</style></head><body><div class="w home">
<p class="card note" id="update"{% if not update %} hidden{% endif %}><b>A new version (<span id="update-v">{{ update.version if update else '' }}</span>) is available.</b><span class="muted" style="flex:1">You have {{ version }}. Download it, then replace the old app.</span><a class="btn acc" id="update-get" href="{{ update.url if update else '#' }}" target="_blank" rel="noopener">Download</a></p>
{% if request.args.get('error') %}<p class="warn">{{ request.args.get('error') }}</p>{% endif %}
{% if not pw[0] %}<p class="warn">Previews work, but PDF and PNG downloads need Playwright: <code>pip install playwright &amp;&amp; playwright install chromium</code></p>{% endif %}
<div class="hero">
<form method="post" action="/jobs" enctype="multipart/form-data" novalidate class="pitch">
<span class="pill"><svg class="lock" width="13" height="13" viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="7" width="10" height="7.5" rx="1.6" fill="currentColor"/><path d="M5.2 7V5.2a2.8 2.8 0 0 1 5.6 0V7" fill="none" stroke="currentColor" stroke-width="1.7"/></svg>Private: your data never leaves this computer</span>
<h1>Health Posters</h1>
<p class="lede">Drop in an Apple Health or Garmin export and get a stack of print-ready posters, and a dashboard to explore them. It all happens right here: nothing is uploaded, ever.</p>
<div id="drop" class="drop strip" tabindex="0" role="button" aria-describedby="drophelp">
<div class="drop-in">
<svg class="drop-ic" viewBox="0 0 96 84" aria-hidden="true">
 <g transform="rotate(-9 30 44)"><rect x="10" y="14" width="40" height="52" rx="3" fill="#E2EBE4" stroke="#C9D8CD"/>
  <rect x="17" y="44" width="4" height="14" rx="1" fill="#2F6B5A"/><rect x="24" y="36" width="4" height="22" rx="1" fill="#2F6B5A"/><rect x="31" y="48" width="4" height="10" rx="1" fill="#2F6B5A"/><rect x="38" y="40" width="4" height="18" rx="1" fill="#2F6B5A"/></g>
 <path d="M34 8h28l12 12v52a3 3 0 0 1-3 3H34a3 3 0 0 1-3-3V11a3 3 0 0 1 3-3z" fill="#fff" stroke="#1F2A2A" stroke-width="1.6"/>
 <path d="M62 8v9a3 3 0 0 0 3 3h9" fill="none" stroke="#1F2A2A" stroke-width="1.6"/>
 <rect x="38" y="26" width="18" height="3" rx="1.5" fill="#1F2A2A" opacity=".75"/><rect x="38" y="33" width="26" height="2.4" rx="1.2" fill="#CFC6B4"/>
 <rect x="38" y="54" width="5" height="13" rx="1" fill="#D9A12B"/><rect x="45" y="47" width="5" height="20" rx="1" fill="#2F6B5A"/><rect x="52" y="57" width="5" height="10" rx="1" fill="#2F6B5A"/><rect x="59" y="43" width="5" height="24" rx="1" fill="#D2572B"/>
 <g class="drop-arrow"><circle cx="76" cy="62" r="14" fill="#D2572B"/><path d="M76 54v14m-6-6 6 6 6-6" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></g>
</svg>
<b id="dropmsg">Drop your export here</b>
<span id="drophelp" class="muted">export.zip from Apple Health or Garmin · or <a href="#" id="pickdir" style="color:inherit">its folder</a><br>It is read right here and never uploaded.</span>
<span class="btn alt drop-btn" id="dropbtn" aria-hidden="true">Choose a file</span>
<div class="bar drop-bar" id="dropbar" hidden><i></i></div></div>
<input type="file" id="export" name="export" accept=".zip,.xml,.gpx,.json,.fit" multiple hidden>
<input type="file" id="exportdir" webkitdirectory multiple hidden>
</div>
<label class="for">Posters for <input type="text" id="person" name="person" placeholder="your name" maxlength="40" autocomplete="given-name"></label>
<div class="row go"><button type="submit" class="acc">Make my posters</button><button type="submit" name="sample" value="1" class="link" formnovalidate>or try it with sample data →</button></div>
<details class="how"><summary>How to export</summary>
<p><b>iPhone:</b> open Health, tap your picture (top right), then <b>Export All Health Data</b>. Send the export.zip to this computer.</p>
<p><b>Garmin:</b> on account.garmin.com go to <b>Data Management → Export Your Data</b>. Garmin emails you a link to the zip.</p></details>
</form>
<div class="fan" aria-label="Some of the posters it makes, from sample data">
<div class="table">
<img src="/static/home/week.jpg" alt="The week, hour by hour" style="left:0;top:58px;transform:rotate(-8deg)">
<img src="/static/home/workouts.jpg" alt="Every workout" style="left:138px;top:16px;transform:rotate(-2.5deg);z-index:2">
<img src="/static/home/walking.jpg" alt="How I walk" style="left:282px;top:38px;transform:rotate(3deg);z-index:3">
<img src="/static/home/wrapped.jpg" alt="Year wrapped" style="left:416px;top:88px;transform:rotate(8.5deg);z-index:1">
</div>
<div class="tags"><span>The week, hour by hour</span><span>Every workout</span><span>How I walk</span><span>Year wrapped</span><span>+ {{ n_posters - 4 }} more</span></div>
</div></div>
<section class="promise" aria-labelledby="promise-h"><h2 id="promise-h"><svg class="lock" width="13" height="13" viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="7" width="10" height="7.5" rx="1.6" fill="currentColor"/><path d="M5.2 7V5.2a2.8 2.8 0 0 1 5.6 0V7" fill="none" stroke="currentColor" stroke-width="1.7"/></svg>Your health data stays on this computer</h2>
<div><b>Never uploaded</b>The app reads your export and draws every poster here, on your own computer. There is no server, no account and no cloud copy, so nobody else ever sees it.</div>
<div><b>Works with Wi‑Fi off</b>Fonts, country borders and place names are all built in. The only thing the app ever asks the internet is whether a newer version is out, and that question carries none of your data.</div>
<div><b>Yours to delete</b>Exports and posters live in one folder on this computer (<code>~/.healthposters</code>). Delete any of them from the app whenever you like.</div>
</section>
{% if jobs %}<h2>Your exports</h2><ul class="clean exports">{% for jid,m in jobs %}<li><a href="/jobs/{{jid}}">{{ m.get('name','export') }}</a><span class="muted">{{ (m.get('summary') or {}).get('first_day','') }} – {{ (m.get('summary') or {}).get('last_day','') }}{% if m.get('status') != 'ready' %} · {{ m.get('status') }}{% endif %}</span></li>{% endfor %}</ul>{% endif %}
<p class="foot">v{{version}}<span id="uptodate"></span> · the pictures above are made from sample data</p>
</div>
<script>
const fill = f => { const b = document.getElementById('dropbar'); b.hidden = false; b.firstChild.style.width = Math.round(f * 100) + '%' };
(function askForUpdate(n) {      // the app asks GitHub in the background: keep asking until the answer is in
  fetch('/api/update').then(r => r.json()).then(u => {
    if (u.state === 'checking') { if (n < 30) setTimeout(() => askForUpdate(n + 1), 1000); return; }
    if (u.state !== 'done') return;
    if (u.newer) {
      document.getElementById('update-v').textContent = u.newer.version;
      document.getElementById('update-get').href = u.newer.url;
      document.getElementById('update').hidden = false;
    } else if (!u.error) document.getElementById('uptodate').textContent = ' · up to date';
  }).catch(() => {});
})(0);
</script>
<script>{
const form=document.querySelector('form[action="/jobs"]'), zone=document.getElementById('drop'), msg=document.getElementById('dropmsg'), help=document.getElementById('drophelp'),
      input=document.getElementById('export'), dir=document.getElementById('exportdir');
let picked=[];   // [{file, path}]
const size=n=>n>1e9?(n/1e9).toFixed(1)+' GB':n>1e6?(n/1e6).toFixed(0)+' MB':Math.max(1,Math.round(n/1e3))+' KB';
const btn=document.getElementById('dropbtn');
const show=()=>{if(!picked.length){msg.textContent='Drop your export here';btn.textContent='Choose a file';zone.classList.remove('has');return}
  btn.textContent='Choose a different file';
  const tot=picked.reduce((a,p)=>a+p.file.size,0), top=new Set(picked.map(p=>p.path.split('/')[0]));
  msg.textContent=(picked.length===1?picked[0].file.name:(top.size===1&&picked[0].path.includes('/')?[...top][0]+' · ':'')+picked.length+' files')+' · '+size(tot);
  zone.classList.add('has')};
const take=list=>{picked=list;show()};
async function walk(entry,prefix){
  if(entry.isFile)return [await new Promise((ok,no)=>entry.file(f=>ok({file:f,path:prefix+f.name}),no))];
  if(!entry.isDirectory)return [];
  const rd=entry.createReader(), out=[];let batch;
  do{batch=await new Promise((ok,no)=>rd.readEntries(ok,no));for(const e of batch)out.push(...await walk(e,prefix+entry.name+'/'))}while(batch.length);
  return out}
zone.addEventListener('click',e=>{if(e.target.id!=='pickdir')input.click()});
zone.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();input.click()}});
document.getElementById('pickdir').addEventListener('click',e=>{e.preventDefault();e.stopPropagation();dir.click()});
// the Mac app's window can only pick files, not folders (a folder can still be dropped)
if(/Mac/.test(navigator.platform)&&!/Safari\//.test(navigator.userAgent)&&!/Chrome|Firefox|Edg/.test(navigator.userAgent))document.getElementById('pickdir').parentNode.replaceChild(document.createTextNode('a folder can be dropped too'),document.getElementById('pickdir'));
input.addEventListener('change',()=>take([...input.files].map(f=>({file:f,path:f.name}))));
dir.addEventListener('change',()=>take([...dir.files].map(f=>({file:f,path:f.webkitRelativePath||f.name}))));
['dragenter','dragover'].forEach(t=>zone.addEventListener(t,e=>{e.preventDefault();zone.classList.add('over')}));
['dragleave','drop'].forEach(t=>zone.addEventListener(t,e=>{e.preventDefault();zone.classList.remove('over')}));
addEventListener('dragover',e=>e.preventDefault());addEventListener('drop',e=>e.preventDefault());   // a missed drop doesn't open the file
zone.addEventListener('drop',async e=>{
  const items=[...(e.dataTransfer.items||[])].map(i=>i.webkitGetAsEntry&&i.webkitGetAsEntry()).filter(Boolean);
  if(items.length){const all=[];for(const it of items)all.push(...await walk(it,''));take(all.filter(p=>!p.path.split('/').pop().startsWith('.')))}
  else take([...e.dataTransfer.files].map(f=>({file:f,path:f.name})))});
form.addEventListener('submit',e=>{
  if(e.submitter&&e.submitter.name==='sample')return;          // sample data: a normal submit
  e.preventDefault();
  if(!picked.length){zone.classList.add('need');msg.textContent='Drop your export here first';zone.focus();return}
  if(!form.reportValidity())return;
  const fd=new FormData();
  for(const [k,v] of new FormData(form))if(!(v instanceof File))fd.append(k,v);
  for(const p of picked)fd.append('export',p.file,p.path);
  const x=new XMLHttpRequest();x.open('POST','/jobs');
  zone.classList.add('busy');form.querySelectorAll('button').forEach(b=>b.disabled=true);fill(0);
  x.upload.onprogress=ev=>{if(ev.lengthComputable){fill(ev.loaded/ev.total);msg.textContent='Handing your export to the app… '+Math.round(ev.loaded/ev.total*100)+'%';help.textContent='It stays on this computer.'}};
  x.onload=()=>{location.href=x.responseURL||'/'};
  x.onerror=()=>{msg.textContent='Upload failed. Is the app still running?';form.querySelectorAll('button').forEach(b=>b.disabled=false)};
  x.send(fd)});
}</script>
</body></html>"""

LIGHTBOX = r"""
<div id="lb" class="lb" role="dialog" aria-modal="true" aria-label="Poster viewer" hidden>
<div class="lb-top">
  <div class="lb-cap"><span id="lb-n"></span><b id="lb-t"></b></div>
  <div class="lb-tools">
    <button type="button" class="lb-b" id="lb-out" aria-label="Zoom out" title="Zoom out (−)">−</button>
    <button type="button" class="lb-b lb-w" id="lb-fit" aria-label="Fit to screen" title="Fit (0)">Fit</button>
    <button type="button" class="lb-b" id="lb-in" aria-label="Zoom in" title="Zoom in (+)">+</button>
    <span class="lb-sep"></span>
    <a class="lb-b lb-w" id="lb-pdf" download>PDF</a><a class="lb-b lb-w" id="lb-png" download>PNG</a>
    <a class="lb-b" id="lb-open" target="_blank" aria-label="Open in a new tab" title="Open in a new tab">↗</a>
    <span class="lb-sep"></span>
    <button type="button" class="lb-b" id="lb-x" aria-label="Close" title="Close (Esc)">✕</button>
  </div>
</div>
<button type="button" class="lb-nav lb-prev" id="lb-prev" aria-label="Previous poster" title="Previous (←)">‹</button>
<button type="button" class="lb-nav lb-next" id="lb-next" aria-label="Next poster" title="Next (→)">›</button>
<div class="lb-view" id="lb-view"><div class="lb-stage" id="lb-stage"><iframe id="lb-f" title="Poster" tabindex="-1"></iframe><div class="lb-shield" id="lb-shield"></div><div class="lb-spin" id="lb-spin"></div></div></div>
<div class="lb-hint" id="lb-hint">Scroll or pinch to zoom · drag to move · ← → for more</div>
</div>
<style>
.lb{position:fixed;inset:0;z-index:50;background:rgba(10,14,16,.78);backdrop-filter:blur(6px) saturate(.9);-webkit-backdrop-filter:blur(6px) saturate(.9);
  opacity:0;transition:opacity .22s ease;font-family:inherit;color:#EEF0EA;user-select:none;-webkit-user-select:none}
.lb.on{opacity:1}
.lb-top{position:absolute;top:0;left:0;right:0;display:flex;align-items:center;gap:16px;padding:14px 18px;z-index:3;pointer-events:none}
.lb-top>*{pointer-events:auto}
.lb-cap{display:flex;gap:12px;align-items:baseline;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-right:auto;
  padding:8px 16px;border-radius:18px;background:rgba(18,24,28,.72);backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);box-shadow:0 4px 14px rgba(0,0,0,.25)}
.lb-cap span{font-size:12px;letter-spacing:.12em;opacity:.65;font-variant-numeric:tabular-nums}.lb-cap b{font-size:17px;font-weight:600}
.lb-tools{display:flex;gap:6px;align-items:center}
.lb-b{height:36px;min-width:36px;padding:0 10px;border-radius:18px;border:1px solid rgba(255,255,255,.14);background:rgba(18,24,28,.72);color:#EEF0EA;
  backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);display:inline-flex;align-items:center;justify-content:center;
  font-family:inherit;font-size:15px;font-weight:600;line-height:1;text-decoration:none;cursor:pointer;transition:background .15s,border-color .15s;box-sizing:border-box;
  box-shadow:0 4px 14px rgba(0,0,0,.25)}
.lb-b:hover{background:rgba(40,50,56,.9);border-color:rgba(255,255,255,.3)}.lb-b:focus-visible,.lb-nav:focus-visible{outline:2px solid #fff;outline-offset:2px}
.lb-w{font-size:13px;padding:0 13px}.lb-sep{width:6px}
.lb-nav{position:absolute;top:50%;transform:translateY(-50%);z-index:3;width:52px;height:52px;border-radius:26px;border:1px solid rgba(255,255,255,.14);
  background:rgba(18,24,28,.72);backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);color:#fff;font-size:30px;display:flex;align-items:center;justify-content:center;
  padding:0 0 4px;cursor:pointer;transition:background .15s,transform .15s;box-shadow:0 6px 18px rgba(0,0,0,.3)}
.lb-nav:hover{background:rgba(40,50,56,.9);transform:translateY(-50%) scale(1.06)}.lb-prev{left:18px}.lb-next{right:18px}
.lb-view{position:absolute;inset:0;overflow:hidden;touch-action:none}
.lb-stage{position:absolute;left:0;top:0;width:816px;height:1088px;transform-origin:0 0;border-radius:4px;
  box-shadow:0 30px 80px rgba(0,0,0,.55),0 0 0 1px rgba(255,255,255,.06);background:#fff}
.lb-stage.anim{transition:transform .22s cubic-bezier(.2,.7,.2,1),opacity .2s ease}
.lb-stage iframe{width:816px;height:1088px;border:0;display:block;border-radius:4px;background:#fff}
.lb-shield{position:absolute;inset:0;cursor:zoom-in}.lb-shield.zoomed{cursor:grab}.lb-shield.drag{cursor:grabbing}
.lb-spin{position:absolute;left:50%;top:50%;width:34px;height:34px;margin:-17px;border-radius:50%;border:3px solid rgba(0,0,0,.12);border-top-color:rgba(0,0,0,.45);animation:lbs .8s linear infinite;display:none}
.lb-stage.loading .lb-spin{display:block}@keyframes lbs{to{transform:rotate(360deg)}}
.lb-hint{position:absolute;bottom:16px;left:50%;transform:translateX(-50%);font-size:12px;padding:7px 14px;border-radius:16px;background:rgba(18,24,28,.8);
  opacity:.8;transition:opacity .6s;pointer-events:none}.lb-hint.gone{opacity:0}
@media (max-width:700px){.lb-nav{width:42px;height:42px;font-size:26px}.lb-prev{left:8px}.lb-next{right:8px}.lb-w{display:none}.lb-sep{display:none}}
@media (prefers-reduced-motion:reduce){.lb,.lb-stage.anim{transition:none}}
.thumb{cursor:zoom-in}
</style>
<script>{
const thumbs=[...document.querySelectorAll('.thumb[data-poster]')];
if(thumbs.length){
const jid=location.pathname.split('/')[2], $=id=>document.getElementById(id);
const lb=$('lb'),view=$('lb-view'),stage=$('lb-stage'),frame=$('lb-f'),shield=$('lb-shield'),hint=$('lb-hint');
const W=816,H=1088,MAXZ=5;
let i=0,s=1,tx=0,ty=0,fitS=1,opener=null,shown=false;
const names=thumbs.map(t=>t.dataset.poster), title=n=>n.replace(/-/g,' ').replace(/^./,c=>c.toUpperCase());
const pads=()=>innerWidth<700?{x:12,top:64,bot:16}:{x:90,top:70,bot:24};
function fit(){const p=pads();fitS=Math.min((innerWidth-2*p.x)/W,(innerHeight-p.top-p.bot)/H);return fitS}
function apply(anim){stage.classList.toggle('anim',!!anim);stage.style.transform=`translate(${tx}px,${ty}px) scale(${s})`;
  shield.classList.toggle('zoomed',s>fitS*1.01)}
function clamp(){const w=W*s,h=H*s,vw=innerWidth,vh=innerHeight,p=pads();
  if(w<=vw-2*p.x)tx=(vw-w)/2;else tx=Math.min(p.x,Math.max(vw-p.x-w,tx));
  if(h<=vh-p.top-p.bot)ty=p.top+(vh-p.top-p.bot-h)/2;else ty=Math.min(p.top,Math.max(vh-p.bot-h,ty))}
function reset(anim){s=fit();clamp();apply(anim)}
function zoomAt(f,cx,cy,anim){const ns=Math.max(fitS,Math.min(fitS*MAXZ,s*f));const k=ns/s;tx=cx-(cx-tx)*k;ty=cy-(cy-ty)*k;s=ns;clamp();apply(anim)}
function show(n,dir){
  i=(n+names.length)%names.length;const nm=names[i];
  $('lb-n').textContent=`${i+1} / ${names.length}`;$('lb-t').textContent=title(nm);
  $('lb-pdf').href=`/jobs/${jid}/file/${nm}.pdf`;$('lb-png').href=`/jobs/${jid}/file/${nm}.png?dpi=300`;$('lb-open').href=`/jobs/${jid}/poster/${nm}.html`;
  stage.classList.add('loading');stage.style.opacity=0;
  reset(false);
  if(dir){tx+=dir*40;apply(false)}
  frame.onload=()=>{stage.classList.remove('loading');requestAnimationFrame(()=>{stage.style.opacity=1;reset(true)})};
  frame.src=`/jobs/${jid}/poster/${nm}.html`;
  history.replaceState(null,'',`#poster=${encodeURIComponent(nm)}`)}
function open(n,from){opener=from||null;lb.hidden=false;document.body.style.overflow='hidden';shown=true;
  requestAnimationFrame(()=>lb.classList.add('on'));show(n,0);$('lb-x').focus();
  hint.classList.remove('gone');clearTimeout(open.t);open.t=setTimeout(()=>hint.classList.add('gone'),2600)}
function close(){if(!shown)return;shown=false;lb.classList.remove('on');document.body.style.overflow='';
  history.replaceState(null,'',location.pathname+location.search);
  setTimeout(()=>{lb.hidden=true;frame.src='about:blank'},220);if(opener)opener.focus()}
thumbs.forEach((t,k)=>t.addEventListener('click',e=>{if(e.metaKey||e.ctrlKey||e.shiftKey||e.button)return;e.preventDefault();open(k,t)}));
$('lb-x').onclick=close;$('lb-prev').onclick=()=>show(i-1,-1);$('lb-next').onclick=()=>show(i+1,1);
$('lb-in').onclick=()=>zoomAt(1.5,innerWidth/2,innerHeight/2,true);$('lb-out').onclick=()=>zoomAt(1/1.5,innerWidth/2,innerHeight/2,true);$('lb-fit').onclick=()=>reset(true);
view.addEventListener('click',e=>{if(e.target===view)close()});
addEventListener('resize',()=>{if(shown){const was=s<=fitS*1.01;fit();if(was)reset(false);else{clamp();apply(false)}}});
addEventListener('keydown',e=>{if(!shown)return;
  if(e.key==='Escape'){e.preventDefault();close()}
  else if(e.key==='ArrowRight'){e.preventDefault();show(i+1,1)}else if(e.key==='ArrowLeft'){e.preventDefault();show(i-1,-1)}
  else if(e.key==='+'||e.key==='='){zoomAt(1.5,innerWidth/2,innerHeight/2,true)}else if(e.key==='-'||e.key==='_'){zoomAt(1/1.5,innerWidth/2,innerHeight/2,true)}
  else if(e.key==='0'){reset(true)}
  else if(e.key==='Tab'){const f=[...lb.querySelectorAll('button,a[href]')].filter(x=>x.offsetParent);const a=f.indexOf(document.activeElement);
    if(e.shiftKey&&a<=0){e.preventDefault();f[f.length-1].focus()}else if(!e.shiftKey&&a===f.length-1){e.preventDefault();f[0].focus()}}});
view.addEventListener('wheel',e=>{if(!shown)return;e.preventDefault();zoomAt(Math.exp(-e.deltaY*(e.ctrlKey?0.01:0.0022)),e.clientX,e.clientY,false)},{passive:false});
// pointers: drag to pan, pinch to zoom, swipe to change poster, double-click to zoom in and out
const pts=new Map();let start=null,pinch=null,lastTap=0,moved=false;
shield.addEventListener('pointerdown',e=>{shield.setPointerCapture(e.pointerId);pts.set(e.pointerId,{x:e.clientX,y:e.clientY});moved=false;
  if(pts.size===1)start={x:e.clientX,y:e.clientY,tx,ty,t:Date.now()};
  if(pts.size===2){const[a,b]=[...pts.values()];pinch={d:Math.hypot(a.x-b.x,a.y-b.y),s,cx:(a.x+b.x)/2,cy:(a.y+b.y)/2,tx,ty}}});
shield.addEventListener('pointermove',e=>{if(!pts.has(e.pointerId))return;pts.set(e.pointerId,{x:e.clientX,y:e.clientY});
  if(pinch&&pts.size>=2){const[a,b]=[...pts.values()];const d=Math.hypot(a.x-b.x,a.y-b.y);const ns=Math.max(fitS,Math.min(fitS*MAXZ,pinch.s*d/pinch.d));
    const k=ns/pinch.s;tx=pinch.cx-(pinch.cx-pinch.tx)*k;ty=pinch.cy-(pinch.cy-pinch.ty)*k;s=ns;clamp();apply(false);moved=true;return}
  if(!start)return;const dx=e.clientX-start.x,dy=e.clientY-start.y;if(Math.abs(dx)+Math.abs(dy)>4)moved=true;
  if(s>fitS*1.01){shield.classList.add('drag');tx=start.tx+dx;ty=start.ty+dy;clamp();apply(false)}
  else{tx=start.tx+dx;apply(false)}});
function up(e){pts.delete(e.pointerId);shield.classList.remove('drag');if(pts.size<2)pinch=null;
  if(pts.size===0&&start){const dx=e.clientX-start.x,fast=Date.now()-start.t<600;
    if(s<=fitS*1.01){if(Math.abs(dx)>70&&fast){show(i+(dx<0?1:-1),dx<0?1:-1)}else reset(true)}
    if(!moved){const now=Date.now();if(now-lastTap<320){if(s>fitS*1.01)reset(true);else zoomAt(2.5,e.clientX,e.clientY,true);lastTap=0}else lastTap=now}
    start=null}}
shield.addEventListener('pointerup',up);shield.addEventListener('pointercancel',up);
const h=decodeURIComponent((location.hash.match(/poster=([^&]+)/)||[])[1]||'');if(h&&names.includes(h))open(names.indexOf(h),thumbs[names.indexOf(h)]);
}}</script>
"""


JOB = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Your posters</title>
<link href="/static/fonts/dmsans.css" rel="stylesheet"><style>""" + BASE_CSS + """</style></head><body><div class="w">
<p><a href="/">← All exports</a></p><h1>{{ m.get('name','Your export') }}</h1>
<p class="private" style="margin:-8px 0 14px"><svg class="lock" width="13" height="13" viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="7" width="10" height="7.5" rx="1.6" fill="currentColor"/><path d="M5.2 7V5.2a2.8 2.8 0 0 1 5.6 0V7" fill="none" stroke="currentColor" stroke-width="1.7"/></svg>Only on this computer: this export and its posters are never uploaded.</p>
{% if m.status in ('loading','building') %}
<div class="card loading"><svg id="bars" viewBox="0 0 600 84" preserveAspectRatio="none" aria-hidden="true"></svg>
<p style="margin:14px 0 2px"><b id="msg">{{ m.message }}</b> <span class="muted" id="pct"></span></p><p class="muted" style="margin:0">Big Apple exports take a minute or two. It all runs on this computer: nothing is uploaded.</p></div>
<script>""" + STRIP_JS + """{const D={{ strip|tojson }},svg=document.getElementById('bars');drawStrip(svg,D,{{ m.progress or 0 }});
const t=setInterval(async()=>{try{const r=await fetch('/jobs/{{jid}}/status');const s=await r.json();document.getElementById('msg').textContent=s.message||'';
drawStrip(svg,D,s.progress||0);document.getElementById('pct').textContent=s.progress?Math.round(s.progress*100)+'%':'';
if(s.status!=='loading'&&s.status!=='building'){clearInterval(t);location.reload()}}catch(e){}},1200)}</script>
{% elif m.status == 'error' %}
<div class="warn"><b>Something went wrong.</b> {{ m.message }}</div><details><summary>Details</summary><pre style="white-space:pre-wrap;font-size:12px">{{ m.trace }}</pre></details>
{% else %}
{% set s = m.summary %}
<p class="sub">{{ s.days }} days · {{ s.first_day }} – {{ s.last_day }} · {{ s.nights }} nights of sleep · {{ s.countries }} countries · {{ s.tracks }} GPS activities · from {{ s.source|title }}</p>
{% if m.get('guessed') %}<p class="muted" style="margin-top:-10px">{% if 'home' in m.guessed %}Home: <b>{{ country_name(m.options.home) }}</b>, the country with the most days in your data. {% endif %}{% if 'units' in m.guessed %}Units: <b>{{ 'miles and feet' if m.options.units == 'imperial' else 'kilometres and metres' }}</b>. {% endif %}<a href="#options">Change</a></p>{% endif %}
{% if not pw[0] %}<p class="warn">PDF and PNG downloads need Playwright: <code>pip install playwright &amp;&amp; playwright install chromium</code></p>{% endif %}
<div class="card" style="display:flex;gap:16px;align-items:center;flex-wrap:wrap;margin-bottom:18px;background:var(--ink);color:#fff;border:0">
<div style="flex:1;min-width:260px"><b style="font-size:20px">Explore your data</b><br><span style="opacity:.8">Every poster as a live dashboard: filter by dates, places and weekdays, tune each view, hover for details and click any day to see everything recorded on it.</span></div>
<div class="row"><a class="btn acc" href="/jobs/{{jid}}/explore">Open the dashboard →</a>{% if s.tracks %}<a class="btn alt" href="/jobs/{{jid}}/hikes">Your hikes →</a>{% endif %}</div></div>
<div class="row" style="margin-bottom:18px"><a class="btn alt" href="/jobs/{{jid}}/all.zip?dpi=150" download>Download all (PDF + PNG)</a><a class="btn alt" href="/jobs/{{jid}}/all.zip?dpi=300" download>Download all, print quality (300 DPI)</a></div>
<div class="grid">{% for p in m.posters %}<div class="tile"><a class="thumb" href="/jobs/{{jid}}/poster/{{p}}.html" target="_blank" data-poster="{{p}}" data-i="{{loop.index0}}" aria-label="View {{ p.replace('-',' ') }}"><iframe src="/jobs/{{jid}}/poster/{{p}}.html" title="{{p}}" loading="lazy" tabindex="-1"></iframe></a>
<div class="row"><b style="flex:1">{{ p.replace('-',' ')|capitalize }}</b><a class="btn alt" href="/jobs/{{jid}}/file/{{p}}.pdf" download>PDF</a><a class="btn alt" href="/jobs/{{jid}}/file/{{p}}.png?dpi=300" download>PNG</a></div></div>{% endfor %}</div>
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
<h2 id="options">Change options</h2><form class="card" method="post" action="/jobs/{{jid}}/options">{% set o = m.options %}""" + OPTIONS_FORM + """<p><button type="submit">Redraw posters</button></p></form>
{% endif %}
<form method="post" action="/jobs/{{jid}}/delete" style="margin-top:28px"><button class="btn alt" type="submit">Delete this export and its posters</button></form>
<script>{const fit=()=>document.querySelectorAll('.thumb').forEach(t=>{const f=t.querySelector('iframe');if(f)f.style.transform='scale('+(t.clientWidth/816)+')'});addEventListener('resize',fit);fit()}</script>
""" + LIGHTBOX + """
</div></body></html>"""


def main(host="127.0.0.1", port=8765, open_browser=True):
    app = create_app()
    if open_browser:
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(f"http://{host}:{port}")).start()
    print(f"Health posters running at http://{host}:{port}  (Ctrl+C to stop)")
    app.run(host=host, port=port, threaded=True, debug=False)
