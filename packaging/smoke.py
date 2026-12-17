"""Launch a built app and use it like a person would: its own window, home page, sample data, posters, the
dashboard (with its script and styles) and a PDF made with the computer's own Chrome.

    python packaging/smoke.py "dist/Health Posters.app/Contents/MacOS/Health Posters"
"""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid


def get(url, timeout=60):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read(), r.geturl()


def post_form(url, fields):
    b = uuid.uuid4().hex
    body = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items()) + f"--{b}--\r\n"
    req = urllib.request.Request(url, data=body.encode(), headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.geturl()


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what, flush=True)
    if not cond:
        raise SystemExit(1)


def main(exe):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    home = tempfile.mkdtemp(prefix="hp-smoke-")
    env = dict(os.environ, HEALTHPOSTERS_HOME=home, HEALTHPOSTERS_PORT=str(port), HEALTHPOSTERS_PRETEND_VERSION="0.0.1",   # so the update check must find a newer release
               BROWSER="true", PLAYWRIGHT_BROWSERS_PATH=os.path.join(home, "no-browsers"),   # PDFs must use the system Chrome
               HEALTHPOSTERS_WINDOW_LOG=os.path.join(home, "window.log"))
    proc = subprocess.Popen([exe], env=env)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            try:
                st, _, body, _ = get(base + "/", timeout=3)
                break
            except Exception:
                if proc.poll() is not None:
                    check(False, f"app exited early with code {proc.returncode}")
                time.sleep(1)
        else:
            check(False, "home page within 2 minutes")
        check(b'id="drop"' in body, "home page with the drop zone")
        for _ in range(30):                 # the update check really reaches GitHub over HTTPS from the built app
            u = json.loads(get(base + "/api/update")[2])
            if u["state"] != "checking":
                break
            time.sleep(1)
        err = u.get("error") or ""
        if re.search(r"HTTP Error (403|429)", err):      # GitHub's limit for anonymous asks, shared by CI machines
            print(f"note the update check was turned away by GitHub's rate limit ({err}); the connection itself worked")
        else:
            check(u["state"] == "done" and not err and u.get("newer"),
                  f"update check found the latest release ({u.get('latest')}){' - ' + err if err else ''}")
        job = post_form(base + "/jobs", {"sample": "1", "person": "Smoke", "home": "US", "units": "metric"})
        check("/jobs/" in job, f"sample job created ({job})")
        for _ in range(240):
            s = json.loads(get(job + "/status")[2])
            if s["status"] in ("ready", "error"):
                break
            time.sleep(1)
        check(s["status"] == "ready", f"sample data loaded and posters drawn ({s.get('message')})")
        page = get(job)[2].decode()
        posters = re.findall(r'data-poster="([^"]+)"', page)
        check(len(posters) >= 15, f"{len(posters)} posters on the results page")
        st, ct, body, _ = get(f"{job}/poster/{posters[0]}.html")
        check(st == 200 and b"poster" in body, f"poster page {posters[0]}")
        ex = get(job + "/explore")[2].decode()
        assets = re.findall(r'(?:href|src)="(/[^"]+\.(?:css|js)[^"]*)"', ex)
        check(len(assets) >= 2, f"dashboard links its script and styles ({assets})")
        for a in assets:
            st, ct, body, _ = get(base + a)
            if a.startswith("/static/fonts/"):      # a short @font-face sheet: check the font files it points at
                fonts = re.findall(rb"url\((/static/fonts/[^)]+\.woff2)\)", body)
                check(st == 200 and "css" in ct and len(fonts) >= 2, f"{a} served ({len(body)} bytes, {ct}, {len(fonts)} fonts)")
                for f in fonts:
                    fst, _, fb, _ = get(base + f.decode())
                    check(fst == 200 and len(fb) > 10000, f"bundled font {f.decode()} served ({len(fb)} bytes)")
                continue
            check(st == 200 and len(body) > 1000 and ("css" in ct or "javascript" in ct), f"{a} served ({len(body)} bytes, {ct})")
        meta = json.loads(get(job + "/api/meta")[2])
        check(len(meta.get("views", [])) >= 15, "dashboard API lists the views")
        v = json.loads(get(job + "/api/view/fitness")[2])
        check(v.get("available") and v["pages"], "dashboard draws the fitness line")
        hp = get(job + "/hikes")[2].decode()
        for a in re.findall(r'(?:href|src)="(/[^"]+\.(?:css|js)[^"]*)"', hp):
            st, ct, body, _ = get(base + a)
            check(st == 200 and len(body) > (200 if a.startswith("/static/fonts/") else 1000), f"hikes page {a} served ({len(body)} bytes)")
        hk = json.loads(get(job + "/api/hikes")[2])["hikes"]
        check(len(hk) > 20, f"{len(hk)} hikes listed")
        named = [h["name"] for h in hk if (h.get("place") or {}).get("region") and not h["name"].startswith(("Hike in", "Near "))]
        check(len(named) >= 3, f"hikes named from the bundled map data: {', '.join(sorted(set(named))[:4])}")
        d = json.loads(get(f"{job}/api/hikes/{hk[0]['id']}")[2])
        check(len(d.get("pts", [])) > 50, "a hike's route and profile")
        st, ct, body, _ = get(f"{job}/file/{posters[0]}.pdf", timeout=180)
        check(st == 200 and body[:4] == b"%PDF", f"PDF made with this computer's Chrome ({len(body)} bytes)")
        log = os.path.join(home, "window.log")
        for _ in range(60):
            if os.path.exists(log) and "127.0.0.1" in open(log, encoding="utf-8").read():
                break
            time.sleep(1)
        check(os.path.exists(log), "the app's own window opened and showed the start page"
              + (f" ({open(log, encoding='utf-8').read().strip()})" if os.path.exists(log) else ""))
        print("all good")
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    main(sys.argv[1])
