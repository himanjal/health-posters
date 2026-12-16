"""Turn poster HTML into standalone HTML, PDF and PNG files.

PDF/PNG use Playwright's headless Chromium (``pip install playwright`` then
``playwright install chromium``). Without it, posters are still written as HTML.
"""
from __future__ import annotations

import base64
import os

from .posters.base import H, W

_FONTS = os.path.join(os.path.dirname(__file__), "web", "static", "fonts")


def _font_css() -> str:
    """DM Sans inlined as data URLs, so a poster file (and its PDF/PNG render) needs no internet."""
    with open(os.path.join(_FONTS, "dmsans.css"), encoding="utf-8") as f:
        css = f.read()
    for name in ("dmsans-latin.woff2", "dmsans-latin-ext.woff2"):
        with open(os.path.join(_FONTS, name), "rb") as f:
            data = base64.b64encode(f.read()).decode("ascii")
        css = css.replace(f"/static/fonts/{name}", f"data:font/woff2;base64,{data}")
    return css


FONT_LINK = f"<style>{_font_css()}</style>"


def standalone(fragment: str, title: str = "Poster") -> str:
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>{FONT_LINK}'
            f'<style>@page{{size:{W}px {H}px;margin:0}}html,body{{margin:0;background:#ddd}}</style></head><body>{fragment}</body></html>')


def playwright_ok() -> tuple[bool, str]:
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
        return True, ""
    except Exception:
        return False, "Install Playwright for PDF/PNG: pip install playwright && playwright install chromium"


def launch(p):
    """A headless browser: Playwright's own Chromium if installed, otherwise the Chrome or Edge
    already on this computer (so the packaged app needn't ship a browser)."""
    errors = []
    for kw in ({}, {"channel": "chrome"}, {"channel": "msedge"}):
        try:
            return p.chromium.launch(**kw)
        except Exception as e:     # not installed: try the next one
            errors.append(str(e).splitlines()[0])
    raise RuntimeError("PDF and PNG need Google Chrome or Microsoft Edge on this computer "
                       "(or: pip install playwright && playwright install chromium). " + " | ".join(errors))


def write(pages: list[tuple[str, str]], out_dir: str, formats=("html", "pdf", "png"), dpi: int = 150,
          progress=lambda msg, frac=None: None) -> list[str]:
    """Write each poster page in the requested formats. ``dpi`` applies to PNG
    (posters are 18x24 in; 300 DPI makes 5400x7200 images)."""
    os.makedirs(out_dir, exist_ok=True)
    written = []
    for slug, frag in pages:
        if "html" in formats:
            p = os.path.join(out_dir, f"{slug}.html")
            with open(p, "w", encoding="utf-8") as f:
                f.write(standalone(frag, slug))
            written.append(p)
    want = [f for f in formats if f in ("pdf", "png")]
    if not want:
        return written
    ok, msg = playwright_ok()
    if not ok:
        raise RuntimeError(msg)
    from playwright.sync_api import sync_playwright
    scale = dpi * 18 / W  # 18 in wide
    with sync_playwright() as p:
        browser = launch(p)
        pdfpage = browser.new_page()
        pngpage = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=scale) if "png" in want else None
        for i, (slug, frag) in enumerate(pages):
            progress(f"Rendering {slug}", i / max(len(pages), 1))
            html = standalone(frag, slug)
            if "pdf" in want:
                pdfpage.set_content(html, wait_until="networkidle")
                pth = os.path.join(out_dir, f"{slug}.pdf")
                pdfpage.pdf(path=pth, width=f"{W}px", height=f"{H}px", print_background=True)
                written.append(pth)
            if pngpage:
                pngpage.set_content(html, wait_until="networkidle")
                pth = os.path.join(out_dir, f"{slug}.png")
                pngpage.locator(".poster").screenshot(path=pth)
                written.append(pth)
        browser.close()
    return written


def combined_pdf(pages: list[tuple[str, str]], path: str) -> str:
    """All posters in one multi-page PDF."""
    ok, msg = playwright_ok()
    if not ok:
        raise RuntimeError(msg)
    from playwright.sync_api import sync_playwright
    body = "".join(f'<div style="break-after:page">{frag}</div>' for _, frag in pages)
    with sync_playwright() as p:
        b = launch(p); pg = b.new_page()
        pg.set_content(standalone(body, "Posters"), wait_until="networkidle")
        pg.pdf(path=path, width=f"{W}px", height=f"{H}px", print_background=True)
        b.close()
    return path
