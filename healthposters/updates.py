"""Is there a newer release? (Only the packaged app asks; set HEALTHPOSTERS_NO_UPDATE_CHECK=1 to never ask.)

One small request to GitHub's public releases API: no data about you or your health is sent.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import urllib.request

from . import __version__

REPO = os.environ.get("HEALTHPOSTERS_REPO", "himanjal/health-posters")
_state: dict = {}
_lock = threading.Lock()


def packaged() -> bool:
    return bool(getattr(sys, "frozen", False))


def _ver(s: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", s)[:3]) or (0,)


def check(timeout: float = 4.0) -> dict | None:
    """{'version', 'url', 'notes'} for a newer release, else None. Asked once per run, in the background."""
    if os.environ.get("HEALTHPOSTERS_NO_UPDATE_CHECK") or not packaged():
        return None
    with _lock:
        if "done" in _state:
            return _state.get("newer")
        if _state.get("running"):
            return None
        _state["running"] = True

    def ask():
        newer = None
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                         headers={"Accept": "application/vnd.github+json", "User-Agent": "healthposters-update-check"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                rel = json.load(r)
            tag = rel.get("tag_name") or ""
            if _ver(tag) > _ver(__version__):
                newer = {"version": tag.lstrip("v"), "url": rel.get("html_url") or f"https://github.com/{REPO}/releases/latest",
                         "notes": (rel.get("name") or "").strip()}
        except Exception:
            pass                       # offline, rate-limited, or no releases yet: say nothing
        with _lock:
            _state.update(done=True, newer=newer, running=False)

    threading.Thread(target=ask, daemon=True).start()
    return None


def result() -> dict | None:
    return _state.get("newer")
