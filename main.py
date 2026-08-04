"""
IDM Clone – entry point.

CRITICAL: multiprocessing.freeze_support() MUST be the very first call
in the if __name__ == "__main__" block for PyInstaller + yt-dlp to work
correctly on Windows without spawning hundreds of processes.
"""

# ── These MUST come before anything else ──────────────────────────────
import sys
import os

# Fix PyInstaller --windowed: sys.stderr/stdout are None without a console
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")

# Ensure project root is importable
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _run_app():
    import traceback
    import faulthandler
    try:
        faulthandler.enable()
    except Exception:
        pass

    def _excepthook(exc_type, exc_value, exc_tb):
        msg = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        try:
            log_path = os.path.join(os.path.expanduser("~"), ".idm_clone", "crash.log")
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            import datetime
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(f"\n{'='*60}\n{datetime.datetime.now()}\n{msg}\n")
        except Exception:
            pass

    sys.excepthook = _excepthook

    # Single-instance lock (Windows) — prevent multiple app windows
    if sys.platform == "win32":
        import ctypes
        _mutex = ctypes.windll.kernel32.CreateMutexW(None, True, "IDMClone_SingleInstance")
        if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            # Another instance is running — bring it to front and exit
            hwnd = ctypes.windll.user32.FindWindowW(None, "Internet Download Manager Clone")
            if hwnd:
                ctypes.windll.user32.ShowWindow(hwnd, 9)   # SW_RESTORE
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            sys.exit(0)

    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import Qt
    from core.database import Database
    from core.download_manager import DownloadManager
    from ui.main_window import MainWindow

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("IDM Clone")
    app.setOrganizationName("IDMClone")
    app.setApplicationVersion("1.0.0")

    db      = Database()
    manager = DownloadManager(db)

    window = MainWindow(db, manager)
    window.apply_initial_theme()
    window.show()

    manager.restore_incomplete()

    if len(sys.argv) > 1:
        url = sys.argv[1].strip()
        if url.startswith(("http://", "https://", "ftp://")):
            window.show_add_dialog()

    sys.exit(app.exec())


if __name__ == "__main__":
    # MUST be first — stops PyInstaller child processes from re-running main()
    import multiprocessing
    multiprocessing.freeze_support()

    _run_app()
