# PyInstaller spec for the Govee LAN Bridge Windows .exe.
#
# Build ON WINDOWS with:  build_exe.bat   (or: pyinstaller govee-bridge.spec)
# Output: dist\GoveeBridge.exe — a single portable file. No installer
# needed: double-click to run. A data\ folder (rooms, zones, Spotify
# token) is created next to the .exe on first run.
#
# Why this cannot be built on Linux/macOS: PyInstaller does not
# cross-compile. A Windows .exe must be built on a Windows machine.
# -*- mode: python ; coding: utf-8 -*-

block_cipher = None

a = Analysis(
    ['bridge.py'],
    pathex=[],
    binaries=[],
    datas=[('static', 'static')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='GoveeBridge',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    # Keep the console: it shows devices found and the URL, and closing
    # it is how you stop the server.
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='static/favicon.ico',
)
