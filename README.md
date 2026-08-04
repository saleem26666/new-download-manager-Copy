# IDM Clone – Python Download Manager

A production-ready Internet Download Manager clone built with **Python + PyQt6**.

---

## Features

| Feature | Detail |
|---|---|
| Multi-segment downloading | Splits files into 1–16 parallel parts for max speed |
| Pause / Resume / Stop | Thread-safe; segments survive app restarts |
| Resume across restarts | Temp segment files kept on disk until merge |
| Auto-category detection | Video, Music, Documents, Compressed, Programs, Images |
| SQLite persistence | Full download history, settings, per-row state |
| Live progress | Per-download progress bar, speed (KB/s – GB/s), ETA |
| Queue management | Configurable max-concurrent limit, auto-starts next |
| Dark & Light themes | One-click toggle; QSS-based, fully customizable |
| Clipboard detection | URL auto-pasted when Add dialog opens |
| File conflict avoidance | Appends `(1)`, `(2)` to avoid overwriting files |

---

## Project Structure

```
python-idm/
├── main.py                    ← App entry point
├── requirements.txt
├── core/
│   ├── database.py            ← SQLite helper (thread-safe)
│   ├── downloader.py          ← Multi-segment QThread engine
│   └── download_manager.py   ← Queue orchestration + signal hub
├── ui/
│   ├── main_window.py         ← QMainWindow (toolbar + sidebar + table)
│   ├── download_table.py      ← Custom QTableWidget with inline progress bars
│   ├── add_url_dialog.py      ← Add-URL dialog (async file info fetch)
│   └── settings_dialog.py    ← Settings (save path, concurrency, theme)
└── assets/
    └── styles/
        ├── dark.qss           ← Dark theme
        └── light.qss          ← Light theme
```

---

## Quick Start

### 1. Install Python ≥ 3.11

Download from [python.org](https://www.python.org/downloads/) or via winget:

```powershell
winget install Python.Python.3.11
```

### 2. Create a virtual environment (recommended)

```powershell
cd python-idm
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```powershell
pip install -r requirements.txt
```

### 4. Run the app

```powershell
python main.py
```

You can also pass a URL directly to open the Add-URL dialog pre-filled:

```powershell
python main.py "https://example.com/bigfile.zip"
```

---

## Settings

Settings are stored in `%USERPROFILE%\.idm_clone\downloads.db` (SQLite).

| Setting | Default | Description |
|---|---|---|
| `save_path` | `~/Downloads` | Default folder for downloaded files |
| `segments` | `8` | Parts per download |
| `max_concurrent` | `3` | Max simultaneous downloads |
| `theme` | `dark` | `dark` or `light` |
| `speed_limit` | `0` | KB/s cap; 0 = unlimited |

---

## How Multi-Segment Downloading Works

1. A `HEAD` request determines total file size and whether the server supports `Accept-Ranges: bytes`.
2. If ranges are supported, the file is split into N equal byte-ranges.
3. Each range is downloaded by a separate `SegmentThread` to `.<filename>.idmtmp/part_XXXX`.
4. A `DownloadWorker` (QThread) monitors aggregate progress and emits Qt signals every 0.5 s.
5. Once all segments complete, they are merged into the final file in order.
6. Temp files are removed after a successful merge.
7. If the download is paused or the app is closed, temp files remain on disk. On resume, each segment thread checks the size of its temp file and restarts from that offset — **nothing is re-downloaded**.

---

## Packaging as a Windows EXE (optional)

```powershell
pip install pyinstaller
pyinstaller --onefile --windowed --name "IDM-Clone" main.py
# Output: dist\IDM-Clone.exe
```
