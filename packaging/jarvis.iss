; inno setup script (free: https://jrsoftware.org/isinfo.php). built by scripts\build_exe.ps1.
; installs for the current user only: no administrator rights, nothing system-wide.
; your data (%appdata%\jarvis) is left alone when jarvis is uninstalled.
#ifndef AppVersion
  #define AppVersion "0.0.1"
#endif

[Setup]
AppId={{6B0E8F52-4C1A-4D55-9E1B-3A7C9D2F5B10}
AppName=jarvis
AppVersion={#AppVersion}
AppPublisher=jarvis
DefaultDirName={autopf}\jarvis
DefaultGroupName=jarvis
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist\installer
OutputBaseFilename=jarvis-setup-{#AppVersion}
SetupIconFile=jarvis.ico
UninstallDisplayIcon={app}\jarvis.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "put a jarvis icon on the desktop"; Flags: unchecked
Name: "startup"; Description: "start jarvis quietly when i sign in to windows"; Flags: unchecked

[Files]
Source: "..\dist\jarvis\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\jarvis"; Filename: "{app}\jarvis.exe"
Name: "{autodesktop}\jarvis"; Filename: "{app}\jarvis.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "jarvis"; ValueData: """{app}\jarvis.exe"" --background"; Tasks: startup

[Run]
Filename: "{app}\jarvis.exe"; Description: "start jarvis now"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  { also removes the start-with-windows entry that jarvis itself may have created from its settings page }
  if CurUninstallStep = usUninstall then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'jarvis');
end;
