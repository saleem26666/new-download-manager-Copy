# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('assets', 'assets')],
    hiddenimports=['PyQt6.QtSvg', 'PyQt6.QtXml', 'PyQt6.QtNetwork', 'requests', 'requests.adapters', 'urllib3', 'certifi', 'charset_normalizer', 'sqlite3', 'yt_dlp', 'yt_dlp.utils', 'yt_dlp.extractor', 'yt_dlp.extractor.common', 'yt_dlp.postprocessor', 'yt_dlp.postprocessor.ffmpeg', 'multiprocessing', 'multiprocessing.freeze_support'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'numpy', 'pandas', 'scipy', 'tkinter', 'test', 'unittest'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='IDM-Clone',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
