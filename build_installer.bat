@echo off
REM Build the full GoveeBridge installer on Windows.
REM Requires: Python 3.10+ with pip, and free Inno Setup 6
REM   (https://jrsoftware.org/isdl.php — install with defaults).
REM Output: installer\GoveeBridgeSetup.exe
setlocal

REM 1. Build the .exe first (skipped if it already exists).
if not exist dist\GoveeBridge.exe (
  echo Building GoveeBridge.exe ...
  call build_exe.bat
  if not exist dist\GoveeBridge.exe (
    echo Failed to build GoveeBridge.exe - see above.
    exit /b 1
  )
) else (
  echo Using existing dist\GoveeBridge.exe
)

REM 2. Find the Inno Setup compiler.
set ISCC=iscc
where iscc >nul 2>nul
if errorlevel 1 (
  if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" (
    set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
  ) else if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" (
    set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
  ) else (
    echo Inno Setup 6 not found. Install it from https://jrsoftware.org/isdl.php
    echo and re-run this script.
    exit /b 1
  )
)

REM 3. Compile the installer.
"%ISCC%" govee-bridge-installer.iss
if exist installer\GoveeBridgeSetup.exe (
  echo.
  echo Built: installer\GoveeBridgeSetup.exe
  echo Run it to install GoveeBridge (Start Menu shortcut, uninstaller included).
) else (
  echo Installer build failed - see the compiler output above.
  exit /b 1
)
