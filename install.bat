@echo off
title PCDrop - Build
cd /d "%~dp0"
echo ==============================
echo       PCDrop Installer
echo ==============================

rem Dependencies are only (re)installed when requirements.txt changed since the
rem last install, when they are missing, or with: install.bat --deps
set NEED_DEPS=1
if /I not "%~1"=="--deps" (
    if exist .deps-stamp fc /b requirements.txt .deps-stamp >nul 2>&1 && set NEED_DEPS=0
)
if "%NEED_DEPS%"=="0" (
    python -c "import pystray, qrcode, PIL, tkinterdnd2, PyInstaller" >nul 2>&1 || set NEED_DEPS=1
)

echo.
if "%NEED_DEPS%"=="1" (
    echo [1/3] Installing dependencies...
    python -m pip install --upgrade pip
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo ERROR: Failed to install dependencies.
        pause
        exit /b 1
    )
    copy /y requirements.txt .deps-stamp >nul
) else (
    echo [1/3] Dependencies already installed, skipped. Use "install.bat --deps" to force.
)

taskkill /F /IM PCDrop.exe >nul 2>&1
if exist PCDrop.exe del /F /Q PCDrop.exe

echo.
echo [2/3] Building PCDrop.exe...
python -m PyInstaller --clean --noconfirm --onefile --noconsole --name PCDrop --add-data "logo;logo" --icon "logo/logo.ico" --collect-all tkinterdnd2 pcdrop.py --distpath .

if errorlevel 1 (
    echo.
    echo ERROR: Build failed.
    pause
    exit /b 1
)

if exist build rmdir /S /Q build
if exist PCDrop.spec del /F /Q PCDrop.spec

echo.
echo [3/3] Build completed!
echo Executable: PCDrop.exe
