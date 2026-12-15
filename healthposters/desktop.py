"""The double-click app: starts the local web app, opens the browser, and shows a small window
to reopen it or quit. Everything runs on this computer; nothing is uploaded anywhere."""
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
    """Is Health Posters already running on this port (opened twice)?"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1.5) as r:
            return b"Health posters" in r.read(4000)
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


def main():
    forced = os.environ.get("HEALTHPOSTERS_PORT")      # tests pick their own port
    if not forced and _ours(PREFERRED_PORT):           # already open: just show it again
        webbrowser.open(f"http://127.0.0.1:{PREFERRED_PORT}/")
        return
    port = int(forced) if forced else _free_port()
    srv = serve(port)
    url = f"http://127.0.0.1:{port}/"
    updates.check()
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
        else:
            root.after(3000, poll)
    root.after(2000, poll)
    root.protocol("WM_DELETE_WINDOW", quit_)
    root.mainloop()


if __name__ == "__main__":
    sys.exit(main())
