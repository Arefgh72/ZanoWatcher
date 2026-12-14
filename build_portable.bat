@echo off
setlocal enabledelayedexpansion

echo === Building ZanoWatcher Portable (Win64) ===

where pyinstaller >nul 2>&1
if errorlevel 1 (
    echo [ERROR] PyInstaller not found. Activate your .venv and run: pip install -r requirements.txt
    exit /b 1
)

echo [1/4] Running unit tests...
python -m pytest -v
if errorlevel 1 (
    echo [ERROR] Tests failed. Aborting build.
    exit /b 1
)

echo [2/4] Building PyInstaller bundle...
pyinstaller --noconfirm --clean ZanoWatcher.spec
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed.
    exit /b 1
)

echo [3/4] Preparing portable folder layout...
if not exist "dist\ZanoWatcher\bin" mkdir "dist\ZanoWatcher\bin"
> "dist\ZanoWatcher\bin\PUT_simplewallet_exe_HERE.txt" (
    echo Place the official Zano simplewallet.exe binary in this folder.
    echo Download from: https://github.com/hyle-team/zano/releases
)

copy /Y "README.md" "dist\ZanoWatcher\README.md" >nul
copy /Y "LICENSE" "dist\ZanoWatcher\LICENSE" >nul
copy /Y "SECURITY.md" "dist\ZanoWatcher\SECURITY.md" >nul

echo [4/4] Creating portable ZIP archive...
powershell -NoProfile -Command "Compress-Archive -Path 'dist\ZanoWatcher\*' -DestinationPath 'dist\ZanoWatcher-Win64-Portable.zip' -Force"
if errorlevel 1 (
    echo [ERROR] Failed to create ZIP archive.
    exit /b 1
)

echo.
echo [SUCCESS] Portable build ready: dist\ZanoWatcher-Win64-Portable.zip
powershell -NoProfile -Command "Get-FileHash 'dist\ZanoWatcher-Win64-Portable.zip' -Algorithm SHA256 | Format-List"
endlocal
