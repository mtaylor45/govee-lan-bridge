@echo off
:: Govee LAN Bridge launcher — double-click to start the bridge in a minimized window.
:: Place this file in the same folder as bridge.py (no editing needed; it finds its own folder).
cd /d "%~dp0"
call venv\Scripts\activate.bat
start "Govee LAN Bridge" /min python bridge.py
exit
