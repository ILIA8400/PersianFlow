[Setup]
AppId=PersianFlow
AppName=PersianFlow
AppVersion=0.7.0
DefaultDirName={localappdata}\Programs\PersianFlow
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile=..\build\icon.ico
UninstallDisplayIcon={app}\PersianFlow.exe
AppMutex=Local\PersianFlowDesktop
OutputDir=..\dist
Compression=lzma2/fast
SolidCompression=yes
#ifdef Offline
OutputBaseFilename=PersianFlow-Offline
#else
OutputBaseFilename=PersianFlow-Setup
#endif
[Languages]
Name: "fa"; MessagesFile: "..\build\Farsi.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"
[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"
Name: "startup"; Description: "{cm:LaunchProgram,PersianFlow} (Windows Startup)"
[Files]
Source: "..\build\app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
#ifdef Offline
Source: "..\build\models\*"; DestDir: "{localappdata}\PersianFlow\models"; Flags: recursesubdirs ignoreversion uninsneveruninstall nocompression
#endif
[Icons]
Name: "{autoprograms}\PersianFlow"; Filename: "{app}\PersianFlow.exe"
Name: "{autodesktop}\PersianFlow"; Filename: "{app}\PersianFlow.exe"; Tasks: desktopicon
[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: PersianFlow; ValueData: """{app}\PersianFlow.exe"" --tray"; Tasks: startup; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: PersianFlow; Tasks: not startup; Flags: deletevalue uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\persianflow"; ValueType: string; ValueData: "URL:PersianFlow"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\persianflow"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\persianflow\shell\open\command"; ValueType: string; ValueData: """{app}\PersianFlow.exe"""
[Run]
Filename: "{app}\PersianFlow.exe"; Description: "{cm:LaunchProgram,PersianFlow}"; Flags: nowait postinstall skipifsilent
