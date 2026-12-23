; Inno Setup recipe. AppVersion comes from the command line: iscc /DAppVersion=1.2.3
[Setup]
; Never change AppId: Windows uses it to recognise an update of the same app.
AppId={{6E0B1F4C-6C0E-4C5B-9C1A-3D9D6A0F7B52}
AppName=DrumFreaks
AppVersion={#AppVersion}
AppPublisher=mattekudacy
AppPublisherURL=https://github.com/mattekudacy/dtx-python
DefaultDirName={autopf}\DrumFreaks
DefaultGroupName=DrumFreaks
DisableProgramGroupPage=yes
; Installs for the current user, so no administrator prompt.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\..\build\icon.ico
UninstallDisplayIcon={app}\DrumFreaks.exe
OutputDir=..\..\release
OutputBaseFilename=DrumFreaks-windows-x64-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; An update must not leave libraries of the old version behind.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\DrumFreaks\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\DrumFreaks"; Filename: "{app}\DrumFreaks.exe"
Name: "{autodesktop}\DrumFreaks"; Filename: "{app}\DrumFreaks.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\DrumFreaks.exe"; Description: "{cm:LaunchProgram,DrumFreaks}"; Flags: nowait postinstall skipifsilent
