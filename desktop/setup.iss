[Setup]
AppId=PersianFlow
AppName=PersianFlow
AppVersion=0.7.0
DefaultDirName={localappdata}\Programs\PersianFlow
DisableDirPage=no
PrivilegesRequired=lowest
Uninstallable=not IsPortable
CreateUninstallRegKey=not IsPortable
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
Source: "..\build\models\*"; DestDir: "{code:ModelDirectory}"; Flags: recursesubdirs ignoreversion uninsneveruninstall nocompression
#endif
[Icons]
Name: "{autoprograms}\PersianFlow"; Filename: "{app}\PersianFlow.exe"; Check: not IsPortable
Name: "{autodesktop}\PersianFlow"; Filename: "{app}\PersianFlow.exe"; Tasks: desktopicon; Check: not IsPortable
[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: PersianFlow; ValueData: """{app}\PersianFlow.exe"" --tray"; Tasks: startup; Flags: uninsdeletevalue; Check: not IsPortable
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: PersianFlow; Tasks: not startup; Flags: deletevalue uninsdeletevalue; Check: not IsPortable
Root: HKCU; Subkey: "Software\Classes\persianflow"; ValueType: string; ValueData: "URL:PersianFlow"; Flags: uninsdeletekey; Check: not IsPortable
Root: HKCU; Subkey: "Software\Classes\persianflow"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""; Check: not IsPortable
Root: HKCU; Subkey: "Software\Classes\persianflow\shell\open\command"; ValueType: string; ValueData: """{app}\PersianFlow.exe"""; Check: not IsPortable
[Run]
Filename: "{app}\PersianFlow.exe"; Description: "{cm:LaunchProgram,PersianFlow}"; Flags: nowait postinstall skipifsilent

[Code]
function IsPortable: Boolean;
begin
  Result := ExpandConstant('{param:PORTABLE|0}') = '1';
end;

function ModelDirectory(Param: String): String;
begin
  if IsPortable then
    Result := ExpandConstant('{app}\data\models')
  else
    Result := ExpandConstant('{localappdata}\PersianFlow\models');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and IsPortable then
    SaveStringToFile(ExpandConstant('{app}\portable.flag'), '1', False);
end;
