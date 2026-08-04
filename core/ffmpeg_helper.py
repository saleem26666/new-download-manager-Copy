"""
ffmpeg_helper – locate or install a portable ffmpeg for yt-dlp.

Without ffmpeg, YouTube downloads are limited to pre-merged streams (~720p)
and MP3 extraction is unavailable.  This module:

  1. Looks for ffmpeg on PATH
  2. Looks for a previously installed portable copy under ~/.idm_clone/ffmpeg
  3. Can download Gyan's Windows essentials build into that folder
"""

from __future__ import annotations

import os
import shutil
import zipfile
import tempfile
from typing import Optional, Callable

APP_DIR = os.path.join(os.path.expanduser("~"), ".idm_clone")
FFMPEG_DIR = os.path.join(APP_DIR, "ffmpeg")
# Official Windows essentials build (includes ffmpeg.exe + ffprobe.exe)
FFMPEG_ZIP_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"


def portable_ffmpeg_exe() -> Optional[str]:
    """Return path to portable ffmpeg.exe if present."""
    candidates = [
        os.path.join(FFMPEG_DIR, "bin", "ffmpeg.exe"),
        os.path.join(FFMPEG_DIR, "ffmpeg.exe"),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    # Nested extract: ffmpeg-*-essentials_build/bin/ffmpeg.exe
    if os.path.isdir(FFMPEG_DIR):
        for root, _dirs, files in os.walk(FFMPEG_DIR):
            if "ffmpeg.exe" in files:
                return os.path.join(root, "ffmpeg.exe")
    return None


def find_ffmpeg() -> Optional[str]:
    """Return absolute path to ffmpeg, or None if not found."""
    portable = portable_ffmpeg_exe()
    if portable:
        return portable
    which = shutil.which("ffmpeg")
    return which


def has_ffmpeg() -> bool:
    return find_ffmpeg() is not None


def ffmpeg_location() -> Optional[str]:
    """
    Directory containing ffmpeg.exe, suitable for yt-dlp's ffmpeg_location option.
    Returns None if ffmpeg is only on PATH (yt-dlp will find it itself).
    """
    portable = portable_ffmpeg_exe()
    if portable:
        return os.path.dirname(portable)
    return None


def install_ffmpeg_portable(
    progress_cb: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Download and extract a portable ffmpeg into FFMPEG_DIR.
    Returns path to ffmpeg.exe.  Raises on failure.
    """
    def _msg(m: str) -> None:
        if progress_cb:
            progress_cb(m)

    os.makedirs(FFMPEG_DIR, exist_ok=True)
    existing = portable_ffmpeg_exe()
    if existing:
        _msg(f"ffmpeg already installed: {existing}")
        return existing

    import urllib.request

    _msg("Downloading ffmpeg (essentials build, ~80 MB)…")
    tmp_zip = os.path.join(tempfile.gettempdir(), "ffmpeg-essentials.zip")
    try:
        urllib.request.urlretrieve(FFMPEG_ZIP_URL, tmp_zip)
    except Exception as exc:
        raise RuntimeError(f"Download failed: {exc}") from exc

    _msg("Extracting ffmpeg…")
    try:
        with zipfile.ZipFile(tmp_zip, "r") as zf:
            zf.extractall(FFMPEG_DIR)
    except Exception as exc:
        raise RuntimeError(f"Extract failed: {exc}") from exc
    finally:
        try:
            os.remove(tmp_zip)
        except OSError:
            pass

    exe = portable_ffmpeg_exe()
    if not exe:
        raise RuntimeError("ffmpeg.exe not found after extract")
    _msg(f"ffmpeg ready: {exe}")
    return exe
