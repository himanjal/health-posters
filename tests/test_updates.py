"""The update check: it must bring its own certificates, and the home page must ask again until the answer is in."""
import io
import json
import threading
import time

import pytest

from healthposters import updates


@pytest.fixture
def packaged(monkeypatch):
    monkeypatch.delenv("HEALTHPOSTERS_NO_UPDATE_CHECK", raising=False)
    monkeypatch.setattr(updates, "packaged", lambda: True)
    monkeypatch.setattr(updates, "_state", {})
    return monkeypatch


def _wait_done():
    for _ in range(100):
        if updates.status()["state"] == "done":
            return updates.status()
        time.sleep(0.02)
    raise AssertionError("update check never finished")


def test_uses_certifi_certificates(packaged):
    seen = {}

    def fake_urlopen(req, timeout=None, context=None):
        seen["context"] = context
        return io.BytesIO(json.dumps({"tag_name": "v9.9.9", "html_url": "https://example.invalid/rel"}).encode())

    packaged.setattr(updates.urllib.request, "urlopen", fake_urlopen)
    updates.check()
    st = _wait_done()
    assert st["newer"]["version"] == "9.9.9" and st["latest"] == "9.9.9" and not st["error"]
    import certifi
    ctx = seen["context"]
    assert ctx is not None and ctx.verify_mode.name == "CERT_REQUIRED"
    assert ctx.cert_store_stats()["x509_ca"] > 50        # certifi's list was loaded, not an empty store
    assert ctx.get_ca_certs()
    assert certifi.where()


def test_status_checking_then_done(packaged):
    gate = threading.Event()

    def slow_urlopen(req, timeout=None, context=None):
        gate.wait(5)
        return io.BytesIO(json.dumps({"tag_name": "v0.0.1"}).encode())

    packaged.setattr(updates.urllib.request, "urlopen", slow_urlopen)
    assert updates.status()["state"] == "checking"         # the page's first look comes before GitHub answers
    gate.set()
    st = _wait_done()
    assert st["newer"] is None and not st["error"]


def test_asks_github_only_once_per_launch(packaged):
    calls = []

    def failing(req, timeout=None, context=None):
        calls.append(1)
        raise OSError("certificate verify failed")

    packaged.setattr(updates.urllib.request, "urlopen", failing)
    updates.check()
    st = _wait_done()
    assert "certificate verify failed" in st["error"] and st["newer"] is None
    for _ in range(5):                                    # later page loads and polls never ask GitHub again
        updates.check()
        updates.status()
    time.sleep(0.1)
    assert len(calls) == 1


def test_off_when_not_packaged(monkeypatch):
    monkeypatch.setattr(updates, "packaged", lambda: False)
    assert updates.status()["state"] == "off"


def test_home_page_asks_for_updates(packaged, tmp_path):
    packaged.setenv("HEALTHPOSTERS_HOME", str(tmp_path))
    packaged.setattr(updates.urllib.request, "urlopen",
                     lambda req, timeout=None, context=None: io.BytesIO(json.dumps({"tag_name": "v9.9.9"}).encode()))
    import importlib

    import healthposters.web.app as webapp
    importlib.reload(webapp)
    c = webapp.create_app().test_client()
    page = c.get("/").get_data(as_text=True)
    assert 'id="update"' in page and "fetch('/api/update')" in page
    _wait_done()
    u = c.get("/api/update").get_json()
    assert u["state"] == "done" and u["newer"]["version"] == "9.9.9"


@pytest.mark.parametrize("tag, shown", [("v0.0.1", False), ("v9.9.9", True)])
def test_banner_only_shows_for_a_newer_version(packaged, tmp_path, tag, shown):
    """The banner is hidden with the hidden attribute: a class that sets display must not show it anyway."""
    from healthposters.render import playwright_ok
    if not playwright_ok()[0]:
        pytest.skip("Playwright not installed")
    from werkzeug.serving import make_server
    from playwright.sync_api import sync_playwright

    packaged.setenv("HEALTHPOSTERS_HOME", str(tmp_path))
    packaged.setattr(updates.urllib.request, "urlopen",
                     lambda req, timeout=None, context=None: io.BytesIO(json.dumps({"tag_name": tag}).encode()))
    import healthposters.web.app as webapp
    srv = make_server("127.0.0.1", 0, webapp.create_app())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page()
            page.goto(f"http://127.0.0.1:{srv.server_port}/")
            page.wait_for_function("document.getElementById('uptodate').textContent || !document.getElementById('update').hidden",
                                   timeout=10000)
            assert page.is_visible("#update") is shown
            if shown:
                assert page.text_content("#update-v") == "9.9.9"
            b.close()
    finally:
        srv.shutdown()
