; GoveeBridge — full Windows installer (Inno Setup 6).
;
; Build ON WINDOWS with:  build_installer.bat
;   (requires free Inno Setup 6: https://jrsoftware.org/isdl.php)
; Output: installer\GoveeBridgeSetup.exe
;
; What you get: a real installed program — Start Menu shortcut,
; optional desktop shortcut, optional launch at Windows startup,
; Add/Remove Programs entry, and an uninstaller.
;
; Per-user install by design (no admin rights needed): the bridge keeps
; its rooms, zones and Spotify token in a data\ folder next to the
; .exe, which must stay writable. A Program Files install would break
; that for standard users, so the default location is
; %LOCALAPPDATA%\Programs\GoveeBridge. Uninstall deliberately leaves
; data\ behind, so reinstalling keeps your rooms, zones and Spotify
; link — delete the folder by hand if you want a clean slate.
;
; Bump AppVersion below (and VersionInfoVersion) for each release.

#define MyAppName "GoveeBridge"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "GoveeBridge"
#define MyAppExeName "GoveeBridge.exe"

[Setup]
AppId={{747A7197-5606-41B9-A7AF-C0DBE7B0E43A}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppVerName={#MyAppName} {#MyAppVersion}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=installer
OutputBaseFilename=GoveeBridgeSetup
SetupIconFile=static\favicon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
VersionInfoVersion={#MyAppVersion}
VersionInfoDescription=Govee LAN Bridge — HTTP to Govee LAN light control
WizardStyle=modern
MinVersion=10.0
Compression=lzma2
SolidCompression=yes
; Close a running bridge before upgrading, so the .exe can be replaced.
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; \
    GroupDescription: "{cm:AdditionalIcons}"; Flags: checked
Name: "startup"; Description: "Launch GoveeBridge when Windows starts"; \
    GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; \
    Tasks: desktopicon

[Registry]
; Optional launch-at-startup (per-user Run key; removed on uninstall).
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; \
    ValueType: string; ValueName: "{#MyAppName}"; \
    ValueData: "{app}\{#MyAppExeName}"; Flags: uninsdeletevalue; \
    Tasks: startup

[Run]
; Offer to launch right after install (opens the UI in the browser).
Filename: "{app}\{#MyAppExeName}"; Description: "Launch GoveeBridge now"; \
    Flags: nowait postinstall skipifsilent
