"""
YtDlpUpdater – silently updates yt-dlp in the background on startup.

• Runs as a QThread so it never blocks the UI.
• Uses `pip install --upgrade yt-dlp` via the same Python interpreter.
• Skips entirely when running as a frozen .exe (sys.executable is the
  bundled app itself — pip cannot upgrade packages inside a PyInstaller
  build; yt-dlp is updated by rebuilding the app with a newer version).
• Emits finished(message) when done (success, up-to-date, or skipped).
• App never crashes if update fails.
"""

import sys
import subprocess

from PyQt6.QtCore import QThread, pyqtSignal


class YtDlpUpdater(QThread):
    """Background yt-dlp auto-updater. Safe to fire-and-forget on startup."""

    finished = pyqtSignal(str)   # human-readable status message

    def run(self) -> None:
        try:
            # Frozen / packaged EXE cannot pip-upgrade its bundled yt-dlp
            if getattr(sys, "frozen", False):
                ver = self._current_version()
                self.finished.emit(
                    f"yt-dlp {ver or '?'} (bundled — update by rebuilding the app)."
                )
                return

            current_ver = self._current_version()

            # CREATE_NO_WINDOW prevents console flash on Windows
            kwargs = {}
            if sys.platform == "win32":
                kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW

            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp"],
                capture_output=True,
                text=True,
                timeout=60,
                **kwargs,
            )
            if result.returncode != 0:
                self.finished.emit("yt-dlp update failed (pip error).")
                return

            new_ver = self._current_version()
            if current_ver != new_ver and new_ver:
                self.finished.emit(f"yt-dlp updated: {current_ver} → {new_ver}")
            else:
                self.finished.emit(f"yt-dlp {new_ver or current_ver} is up to date.")

        except subprocess.TimeoutExpired:
            self.finished.emit("yt-dlp update timed out (no internet?).")
        except Exception as exc:
            self.finished.emit(f"yt-dlp auto-update skipped: {exc}")

    @staticmethod
    def _current_version() -> str:
        try:
            import yt_dlp
            return getattr(yt_dlp.version, "__version__", "")
        except Exception:
            return ""
