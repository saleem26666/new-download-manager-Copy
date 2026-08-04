"""
ClipboardMonitor – watches the system clipboard for media URLs.

• Runs as a QTimer on the main thread (clipboard API is not thread-safe).
• Emits url_detected(url) the first time a new media URL appears.
• Ignores duplicates until the clipboard changes to something else first.
• Recognises YouTube, Facebook, TikTok, Instagram, Twitter/X, Dailymotion,
  Vimeo, Twitch, Reddit, Bilibili, Rumble — and any direct file link.
"""

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication

from core.youtube_downloader import is_media_url

DIRECT_EXTS = (
    ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2",
    ".mp4", ".mkv", ".avi", ".mov", ".webm",
    ".mp3", ".flac", ".wav", ".aac", ".m4a",
    ".pdf", ".docx", ".xlsx", ".pptx", ".epub",
    ".exe", ".msi", ".apk", ".dmg",
    ".iso", ".img",
)

def is_downloadable_url(url: str) -> bool:
    """Return True if the URL looks like a media site OR a direct file link."""
    if not url.startswith(("http://", "https://", "ftp://")):
        return False
    if is_media_url(url):
        return True
    # Direct file download link
    path = url.split("?")[0].lower()
    return any(path.endswith(ext) for ext in DIRECT_EXTS)


class ClipboardMonitor(QObject):
    """Attach to main window; call start() after the window is shown."""

    url_detected = pyqtSignal(str)   # emitted with the new URL

    INTERVAL_MS = 1500   # check every 1.5 s

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last_seen: str = ""
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._check)

    def start(self) -> None:
        # Seed _last_seen so we don't trigger on whatever is already in clipboard
        self._last_seen = QGuiApplication.clipboard().text().strip()
        self._timer.start(self.INTERVAL_MS)

    def stop(self) -> None:
        self._timer.stop()

    def _check(self) -> None:
        text = QGuiApplication.clipboard().text().strip()
        if text and text != self._last_seen and is_downloadable_url(text):
            self._last_seen = text
            self.url_detected.emit(text)
        elif text != self._last_seen:
            # clipboard changed to non-URL — reset so we re-detect if URL comes back
            self._last_seen = text
