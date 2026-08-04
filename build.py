"""
build.py – Compile IDM Clone into a single Windows EXE using PyInstaller.

Usage:
    python build.py

Output:  dist\IDM-Clone.exe   (~60–100 MB)

Notes
-----
• yt-dlp is NOT bundled; the app downloads/updates it at runtime via pip.
  This keeps the EXE compact and ensures yt-dlp is always current.
• ffmpeg is also NOT bundled; users install it separately for 1080p support.
• The EXE is standalone — no Python installation required on the target PC.
"""

import os
import sys
import subprocess
import shutil

# ── Paths ──────────────────────────────────────────────────────────────
ROOT       = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(ROOT, "assets")
ICON_PATH  = os.path.join(ASSETS_DIR, "icons", "app.ico")
DIST_DIR   = os.path.join(ROOT, "dist")
BUILD_DIR  = os.path.join(ROOT, "build")

APP_NAME = "IDM-Clone"


def ensure_pyinstaller() -> None:
    try:
        import PyInstaller
        print(f"[OK] PyInstaller {PyInstaller.__version__} found.")
    except ImportError:
        print("[...] Installing PyInstaller…")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])
        print("[OK] PyInstaller installed.")


def clean_previous() -> None:
    for d in (DIST_DIR, BUILD_DIR):
        if os.path.exists(d):
            shutil.rmtree(d)
            print(f"[OK] Removed old {d}")
    spec = os.path.join(ROOT, f"{APP_NAME}.spec")
    if os.path.exists(spec):
        os.remove(spec)


def build() -> None:
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile",
        "--windowed",                          # no console window
        f"--name={APP_NAME}",
        "--clean",
        "--noconfirm",

        # Include assets (styles + icons)
        f"--add-data={ASSETS_DIR}{os.pathsep}assets",

        # Hidden imports that PyInstaller might miss
        "--hidden-import=PyQt6.QtSvg",
        "--hidden-import=PyQt6.QtXml",
        "--hidden-import=requests",
        "--hidden-import=sqlite3",
        "--hidden-import=yt_dlp",
        "--hidden-import=yt_dlp.utils",
        "--hidden-import=yt_dlp.extractor",
        "--hidden-import=yt_dlp.postprocessor",

        # Exclude unnecessary heavy modules to keep size down
        "--exclude-module=matplotlib",
        "--exclude-module=numpy",
        "--exclude-module=pandas",
        "--exclude-module=scipy",
        "--exclude-module=PIL",
        "--exclude-module=tkinter",
        "--exclude-module=unittest",

        os.path.join(ROOT, "main.py"),
    ]

    # Add icon if it exists
    if os.path.exists(ICON_PATH):
        cmd.insert(-1, f"--icon={ICON_PATH}")
        print(f"[OK] Using icon: {ICON_PATH}")
    else:
        print(f"[--] No icon found at {ICON_PATH} — building without icon.")
        print("     To add an icon: place a 256x256 .ico file at assets/icons/app.ico")

    print("\n" + "=" * 60)
    print(f"  Building {APP_NAME}.exe …")
    print("=" * 60 + "\n")
    subprocess.check_call(cmd, cwd=ROOT)


def post_build() -> None:
    exe = os.path.join(DIST_DIR, f"{APP_NAME}.exe")
    if os.path.exists(exe):
        size_mb = os.path.getsize(exe) / (1024 * 1024)
        print("\n" + "=" * 60)
        print(f"  ✅  Build successful!")
        print(f"  📦  Output : {exe}")
        print(f"  📏  Size   : {size_mb:.1f} MB")
        print("=" * 60)
        print("\nNotes:")
        print("  • yt-dlp updates automatically at runtime (pip install --upgrade yt-dlp)")
        print("  • For 1080p YouTube: install ffmpeg  →  winget install Gyan.FFmpeg")
    else:
        print("\n❌  Build failed — EXE not found.")
        sys.exit(1)


if __name__ == "__main__":
    print("IDM Clone – PyInstaller Build Script")
    print("=" * 60)
    ensure_pyinstaller()
    clean_previous()
    build()
    post_build()
