@echo off
title IDM Clone - Build EXE
echo.
echo ============================================================
echo   IDM Clone - EXE Builder
echo ============================================================
echo.

:: Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found! Install Python 3.10+ from python.org
    pause
    exit /b 1
)

:: Install requirements
echo [1/4] Installing dependencies...
pip install -r requirements.txt --quiet
pip install pyinstaller --quiet

:: Clean old build
echo [2/4] Cleaning old builds...
if exist dist rmdir /s /q dist
if exist build rmdir /s /q build
if exist "IDM-Clone.spec" del "IDM-Clone.spec"

:: Build EXE
echo [3/4] Building EXE (may take 2-5 minutes)...
python -m PyInstaller ^
    --onefile ^
    --windowed ^
    --name="IDM-Clone" ^
    --clean ^
    --noconfirm ^
    --add-data="assets;assets" ^
    --hidden-import=PyQt6.QtSvg ^
    --hidden-import=PyQt6.QtXml ^
    --hidden-import=PyQt6.QtNetwork ^
    --hidden-import=requests ^
    --hidden-import=requests.adapters ^
    --hidden-import=urllib3 ^
    --hidden-import=certifi ^
    --hidden-import=charset_normalizer ^
    --hidden-import=sqlite3 ^
    --hidden-import=yt_dlp ^
    --hidden-import=yt_dlp.utils ^
    --hidden-import=yt_dlp.extractor ^
    --hidden-import=yt_dlp.extractor.common ^
    --hidden-import=yt_dlp.postprocessor ^
    --hidden-import=yt_dlp.postprocessor.ffmpeg ^
    --hidden-import=multiprocessing ^
    --hidden-import=multiprocessing.freeze_support ^
    --exclude-module=matplotlib ^
    --exclude-module=numpy ^
    --exclude-module=pandas ^
    --exclude-module=scipy ^
    --exclude-module=tkinter ^
    --exclude-module=test ^
    --exclude-module=unittest ^
    main.py

if errorlevel 1 (
    echo.
    echo [ERROR] Build failed! See output above.
    pause
    exit /b 1
)

echo [4/4] Build complete!
echo.
echo ============================================================
echo   OUTPUT: dist\IDM-Clone.exe
echo ============================================================
echo.

:: Show file size
for %%F in (dist\IDM-Clone.exe) do echo   Size: %%~zF bytes

echo.
echo   NEXT STEPS:
echo   1. Copy dist\IDM-Clone.exe anywhere
echo   2. Load extension\  in Chrome (chrome://extensions - Developer mode)
echo   3. Run IDM-Clone.exe and start downloading!
echo.
pause
