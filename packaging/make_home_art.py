"""Render the home page's poster pictures and step strip from the made-up sample data (never anyone's real data).

Run after changing one of these posters:  python packaging/make_home_art.py
Needs Playwright's Chromium (or Chrome) and Pillow. Writes healthposters/web/static/home/.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from PIL import Image  # noqa: E402

from healthposters.demo import make_demo  # noqa: E402
from healthposters.loaders import load  # noqa: E402
from healthposters.posters import Options, render_one  # noqa: E402
from healthposters.posters.base import place_info  # noqa: E402
from healthposters.render import write  # noqa: E402

OUT = os.path.join(os.path.dirname(HERE), "healthposters", "web", "static", "home")
POSTERS = [("steps_barcode", "steps"), ("week_clock", "week"), ("walking", "walking"), ("wrapped", "wrapped")]


def main():
    os.makedirs(OUT, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        data = load(make_demo(os.path.join(tmp, "sample.zip")))
        opts = Options(person="Alex")
        for pid, name in POSTERS:
            pages = render_one(data, opts, pid)
            slug, html = pages[-1] if pid == "wrapped" else pages[0]     # the latest year's wrapped
            png = write([(slug, html)], tmp, formats=("png",), dpi=36)[0]
            Image.open(png).convert("RGB").save(os.path.join(OUT, name + ".jpg"), quality=86, optimize=True)
        # one year of steps, coloured by where they were walked, for the drop zone
        P = place_info(data)
        s = data.daily.steps.dropna()
        s = s[s.index.year == 2024]
        strip = [[int(v), P.color.get(t, "#B8AE98")] for t, v in s.items()]
        with open(os.path.join(OUT, "strip.json"), "w") as f:
            json.dump(strip, f, separators=(",", ":"))
    print("wrote", sorted(os.listdir(OUT)))


if __name__ == "__main__":
    main()
