"""The double-click app: starts the local web app and shows it in its own window (the system's web view:
WebKit on a Mac, Edge WebView2 on Windows). Closing the window quits. Where there is no web view, it falls
back to the web browser and a small window to reopen it or quit. Everything runs on this computer."""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

from . import __version__, updates

PREFERRED_PORT = 8765


def _ours(port: int) -> bool:
    """Is this same version of Health Posters already running on this port (opened twice)?
    An older copy left running there (a previous version, or one started from a terminal) is not
    reused: its pages would be the old ones. This copy then runs on another port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1.5) as r:
            return r.headers.get("X-Health-Posters") == __version__
    except Exception:
        return False


def _free_port() -> int:
    for port in (PREFERRED_PORT, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("No free port")


def serve(port: int):
    from werkzeug.serving import make_server
    from .web.app import create_app
    srv = make_server("127.0.0.1", port, create_app(), threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _webview():
    """pywebview, if this computer can show the app in its own window; else None."""
    if os.environ.get("HEALTHPOSTERS_USE_BROWSER"):     # use the web browser instead
        return None
    try:
        import webview
        if os.name == "nt":                            # without the WebView2 runtime pywebview would use Internet Explorer
            from webview.platforms import winforms
            if winforms.renderer != "edgechromium":
                return None
        elif sys.platform != "darwin":
            return None                                # Linux: GTK/Qt web views are rarely installed; use the browser
        return webview
    except Exception:
        return None


def _window(webview, url: str) -> bool:
    """Show the app in its own window until it is closed. False if the window couldn't be shown."""
    from webview.menu import Menu, MenuAction
    webview.settings["ALLOW_DOWNLOADS"] = True                   # posters and zips: a Save dialog
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True    # links that open a new tab go to the web browser
    win = webview.create_window("Health Posters", url, width=1320, height=880, min_size=(860, 600),
                                text_select=True, background_color="#F4F0E8")

    log = os.environ.get("HEALTHPOSTERS_WINDOW_LOG")     # the launch test checks that the window showed the app
    if log:
        def loaded():
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"loaded {win.get_current_url()}\n")
        win.events.loaded += loaded

    def in_browser():
        webbrowser.open(win.get_current_url() or url)
    menu = [Menu("Health Posters", [MenuAction("Start page", lambda: win.load_url(url)),
                                    MenuAction("Open this page in your web browser", in_browser)])]
    home = os.path.expanduser(os.environ.get("HEALTHPOSTERS_HOME", "~/.healthposters"))
    try:
        webview.start(menu=menu, private_mode=False, storage_path=os.path.join(home, "window"))
    except Exception:
        return False
    return True


def main():
    forced = os.environ.get("HEALTHPOSTERS_PORT")      # tests pick their own port
    wv = _webview()
    if not forced and _ours(PREFERRED_PORT):           # already open: just show it again
        url = f"http://127.0.0.1:{PREFERRED_PORT}/"
        if not (wv and _window(wv, url)):
            webbrowser.open(url)
        return
    port = int(forced) if forced else _free_port()
    srv = serve(port)
    url = f"http://127.0.0.1:{port}/"
    updates.check()
    if wv and _window(wv, url):                        # the window was closed: quit
        srv.shutdown()
        return
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        import tkinter as tk
        from tkinter import ttk
        root = tk.Tk()
    except Exception:                         # no window toolkit or no screen: keep running until stopped
        print(f"Health Posters is running at {url}  (close this window to stop)")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return
    root.title("Health Posters")
    root.resizable(False, False)
    frm = ttk.Frame(root, padding=22)
    frm.grid()
    ttk.Label(frm, text="Health Posters is running", font=("Helvetica", 16, "bold")).grid(column=0, row=0, columnspan=2, sticky="w")
    ttk.Label(frm, text="It opened in your web browser. Your data stays on this computer.\n"
                        "Keep this window open while you use it; quitting stops the app.",
              justify="left").grid(column=0, row=1, columnspan=2, sticky="w", pady=(6, 14))
    ttk.Button(frm, text="Open in browser", command=lambda: webbrowser.open(url)).grid(column=0, row=2, sticky="w")

    def quit_():
        srv.shutdown()
        root.destroy()
    ttk.Button(frm, text="Quit", command=quit_).grid(column=1, row=2, sticky="e")
    note = ttk.Label(frm, text=f"Version {__version__}", foreground="#777")
    note.grid(column=0, row=3, columnspan=2, sticky="w", pady=(14, 0))
    get = ttk.Button(frm, text="Download the new version")

    def poll():
        new = updates.result()
        if new:
            note.configure(text=f"Version {new['version']} is available (you have {__version__}).", foreground="#B5461D")
            get.configure(command=lambda: webbrowser.open(new["url"]))
            get.grid(column=0, row=4, columnspan=2, sticky="w", pady=(6, 0))
        elif updates.status()["state"] == "checking":     # local only: stop once the startup check has answered
            root.after(3000, poll)
    root.after(2000, poll)
    root.protocol("WM_DELETE_WINDOW", quit_)
    root.mainloop()


if __name__ == "__main__":
    sys.exit(main())
