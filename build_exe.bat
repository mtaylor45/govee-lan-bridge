@echo off
REM Build GoveeBridge.exe on Windows. Run once from this folder.
REM Requires Python 3.10+ with pip. Output: dist\GoveeBridge.exe
setlocal
python --version || (echo Python is not installed or not on PATH. & exit /b 1)
pip install --upgrade pyinstaller
pyinstaller govee-bridge.spec
if exist dist\GoveeBridge.exe (
  echo.
  echo Built: dist\GoveeBridge.exe
  echo Double-click it to run. Keep its console window open while serving.
) else (
  echo Build failed - see the PyInstaller output above.
  exit /b 1
)
