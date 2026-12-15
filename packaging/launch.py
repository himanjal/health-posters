"""Entry point for the packaged app (PyInstaller)."""
import multiprocessing

from healthposters.desktop import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
