"""Is there a newer release? (Only the packaged app asks; set HEALTHPOSTERS_NO_UPDATE_CHECK=1 to never ask.)

One small request to GitHub's public releases API: no data about you or your health is sent.

The packaged Mac app carries its own OpenSSL, which looks for certificates in a folder that only exists on the
machine that built it, so the request must bring its own certificate list (certifi) or it can never succeed.
"""
from __future__ import annotations

import json
import os
import re
import ssl
import sys
import threading
import time
import urllib.request

from . import __version__

REPO = os.environ.get("HEALTHPOSTERS_REPO", "himanjal/health-posters")
_state: dict = {}
_lock = threading.Lock()


def packaged() -> bool:
    return bool(getattr(sys, "frozen", False))


def _context() -> ssl.SSLContext:
    """Certificates to trust GitHub with: the system's (enough on Windows, and on a network that adds its own),
    plus certifi's list, which is all the packaged Mac app has."""
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return ctx


def _current() -> str:
    return os.environ.get("HEALTHPOSTERS_PRETEND_VERSION") or __version__     # the launch test pretends to be old


def _ver(s: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", s)[:3]) or (0,)


def check(timeout: float = 4.0) -> dict | None:
    """{'version', 'url', 'notes'} for a newer release, else None. Asked once per run, in the background."""
    if os.environ.get("HEALTHPOSTERS_NO_UPDATE_CHECK") or not packaged():
        return None
    with _lock:
        if "done" in _state and not (_state.get("error") and time.time() - _state.get("at", 0) > 300):
            return _state.get("newer")      # asked already (a failed ask is tried again after five minutes)
        if _state.get("running"):
            return None
        _state["running"] = True

    def ask():
        newer = latest = None
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                         headers={"Accept": "application/vnd.github+json", "User-Agent": "healthposters-update-check"})
            with urllib.request.urlopen(req, timeout=timeout, context=_context()) as r:
                rel = json.load(r)
            tag = rel.get("tag_name") or ""
            latest = tag.lstrip("v")
            if _ver(tag) > _ver(_current()):
                newer = {"version": tag.lstrip("v"), "url": rel.get("html_url") or f"https://github.com/{REPO}/releases/latest",
                         "notes": (rel.get("name") or "").strip()}
        except Exception as e:         # offline, rate-limited, or no releases yet: say nothing to the person
            error = f"{type(e).__name__}: {e}"
        else:
            error = None
        with _lock:
            _state.update(done=True, at=time.time(), newer=newer, running=False, error=error, latest=None if error else latest)

    threading.Thread(target=ask, daemon=True).start()
    return None


def result() -> dict | None:
    return _state.get("newer")


def status() -> dict:
    """For the page, which asks again until the answer is in: off, checking, or done (with newer, or None)."""
    if os.environ.get("HEALTHPOSTERS_NO_UPDATE_CHECK") or not packaged():
        return {"state": "off", "version": _current()}
    check()
    with _lock:
        if "done" not in _state:
            return {"state": "checking", "version": _current()}
        return {"state": "done", "version": _current(), "newer": _state.get("newer"),
                "latest": _state.get("latest"), "error": _state.get("error")}
