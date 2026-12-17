# PyInstaller recipe for the double-click app.  Build with:  pyinstaller packaging/healthposters.spec
# (run packaging/make_icon.py first). Makes "Health Posters.app" on a Mac, "Health Posters.exe" on Windows.
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

HERE = os.path.dirname(os.path.abspath(SPEC))
NAME = "Health Posters"
icon = None
if sys.platform == "darwin" and os.path.exists(os.path.join(HERE, "icon.icns")):
    icon = os.path.join(HERE, "icon.icns")
elif os.path.exists(os.path.join(HERE, "icon.ico")):
    icon = os.path.join(HERE, "icon.ico")

datas = collect_data_files("healthposters") + collect_data_files("tzdata")
try:                                    # certificates for the update check: the bundled OpenSSL can't find the system's on a Mac
    datas += collect_data_files("certifi")
except Exception:
    pass
hidden = collect_submodules("healthposters") + collect_submodules("tzdata")
try:                                    # PDF/PNG: Playwright drives the Chrome or Edge already on the computer
    datas += collect_data_files("playwright", include_py_files=False)
    hidden += collect_submodules("playwright")
except Exception:
    pass
try:                                    # the app's own window: WebKit on a Mac, Edge WebView2 on Windows
    import webview  # noqa: F401
    datas += collect_data_files("webview", subdir="js")
    if sys.platform == "darwin":
        hidden += ["webview.platforms.cocoa"]
    elif sys.platform == "win32":
        datas += collect_data_files("webview", subdir="lib")
        hidden += ["webview.platforms.winforms", "webview.platforms.edgechromium", "clr"]
except ImportError:
    pass

a = Analysis([os.path.join(HERE, "launch.py")], pathex=[os.path.dirname(HERE)], datas=datas, hiddenimports=hidden,
             excludes=["matplotlib", "scipy", "IPython", "pytest", "PIL"], noarchive=False)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=NAME, console=False, icon=icon, argv_emulation=False)
    coll = COLLECT(exe, a.binaries, a.datas, name=NAME)
    app = BUNDLE(coll, name=f"{NAME}.app", icon=icon, bundle_identifier="io.github.healthposters",
                 info_plist={"CFBundleShortVersionString": os.environ.get("HP_VERSION", "0.1.0"),
                             "NSHighResolutionCapable": True, "LSApplicationCategoryType": "public.app-category.healthcare-fitness"})
else:                                   # one file to double-click on Windows (and Linux)
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name=NAME, console=False, icon=icon, upx=False)
