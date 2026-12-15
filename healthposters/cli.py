"""Command line: ``healthposters serve`` (web app) or ``healthposters build`` (batch)."""
from __future__ import annotations

import argparse
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="healthposters", description="Infographic posters from Apple Health or Garmin exports.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("app", help="Run as the desktop app: a small window, and the web app in your browser")
    s = sub.add_parser("serve", help="Run the local web app")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--no-browser", action="store_true")
    b = sub.add_parser("build", help="Make posters from an export without the web app")
    b.add_argument("export", help="export.zip, an unzipped export folder, or a Garmin export zip")
    b.add_argument("-o", "--out", default="posters")
    b.add_argument("--formats", default="html,pdf,png", help="comma list of html, pdf, png")
    b.add_argument("--dpi", type=int, default=150, help="PNG resolution (posters are 18x24 in)")
    b.add_argument("--name", default="")
    b.add_argument("--units", choices=["imperial", "metric"], default="imperial")
    b.add_argument("--home", default=None, help="ISO country code to fill days with no location, e.g. US")
    b.add_argument("--trip", action="append", default=[], help="start,end,CC  (repeatable)")
    b.add_argument("--chapter", action="append", default=[], help="name,start,end  (repeatable)")
    b.add_argument("--timeline", default=None, help="Google Maps Timeline export (Timeline.json or Takeout zip) for extra locations")
    b.add_argument("--event", action="append", default=[], help="date,label to mark on timelines  (repeatable)")
    b.add_argument("--only", default="", help="comma list of poster ids")
    b.add_argument("--combined", action="store_true", help="also write all posters into one PDF")
    dg = sub.add_parser("diagnose", help="Show what the export contains on days with no location (counts only, no health values)")
    dg.add_argument("export")
    dg.add_argument("--home", default=None, help="home country code, as set in the app")
    dg.add_argument("--trip", action="append", default=[], help="start,end,CC already added (repeatable)")
    dg.add_argument("--range", default=None, help="only this stretch: START,END")
    dm = sub.add_parser("demo", help="Write a made-up sample Apple Health export to try the app with")
    dm.add_argument("out", nargs="?", default="sample-export.zip")
    a = ap.parse_args(argv)
    if a.cmd == "demo":
        from .demo import make_demo
        print("Wrote", make_demo(a.out), "(four years of a fictional person's data)")
        return
    if a.cmd == "diagnose":
        from .diagnose import diagnose
        split = lambda xs: [tuple(p.strip() for p in x.split(",")) for x in xs]
        diagnose(a.export, a.home, split(a.trip), only=tuple(a.range.split(",")) if a.range else None)
        return

    if a.cmd == "app":
        from .desktop import main as app
        return app()
    if a.cmd == "serve":
        from .web.app import main as serve
        serve(a.host, a.port, not a.no_browser)
        return
    from .loaders import load
    from .posters import Options, catalogue, generate
    from .render import combined_pdf, write

    def progress(msg, frac=None):
        sys.stderr.write(f"\r{msg:<40} {'' if frac is None else f'{frac*100:5.1f}%'}")
        sys.stderr.flush()
    data = load(a.export, progress=progress)
    sys.stderr.write("\n")
    split = lambda xs: [tuple(p.strip() for p in x.split(",")) for x in xs]
    extra = None
    if a.timeline:
        from .loaders.timeline import load_timeline
        extra = load_timeline(a.timeline)
        print(f"Google Timeline: {len(extra)} days with a location")
    data = data.with_places(a.home, split(a.trip), extra)
    for c in catalogue(data):
        print(("✓ " if c["available"] else "– ") + c["title"] + ("" if c["available"] else f"  ({c['reason']})"))
    opts = Options(units=a.units, person=a.name, chapters=split(a.chapter), events=[tuple(x.split(',', 1)) for x in a.event])
    pages = generate(data, opts, [x for x in a.only.split(",") if x] or None)
    files = write(pages, a.out, formats=tuple(a.formats.split(",")), dpi=a.dpi, progress=progress)
    if a.combined:
        files.append(combined_pdf(pages, f"{a.out}/all-posters.pdf"))
    sys.stderr.write("\n")
    print(f"Wrote {len(files)} files to {a.out}/")
    for n in data.notes:
        print("Note:", n)


if __name__ == "__main__":
    main()
