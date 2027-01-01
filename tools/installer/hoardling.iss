; Inno Setup's recipe for the Windows installer. Run it through build.py, which passes Version, Source, Output and Repo.
[Setup]
AppId={{B0E2C4A6-6D0F-4C59-9B0C-3D5A1E7F42D8}
AppName=Hoardling3D
AppVersion={#Version}
AppPublisher=Jim Callahan
AppPublisherURL=https://github.com/irishukulele/Hoardling3D
AppSupportURL=https://github.com/irishukulele/Hoardling3D/issues
DefaultDirName={autopf}\Hoardling3D
DefaultGroupName=Hoardling3D
DisableProgramGroupPage=yes
; For this user only, so it doesn't ask for an administrator's password.
PrivilegesRequired=lowest
LicenseFile={#Repo}\LICENSE.md
SetupIconFile={#Repo}\hoardling\resources\icon.ico
UninstallDisplayIcon={app}\Hoardling3D.exe
OutputDir={#Output}
OutputBaseFilename=Hoardling3D-{#Version}-Windows-Setup
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; Parts of an older version that this one no longer has. Libraries and settings are stored elsewhere.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Hoardling3D"; Filename: "{app}\Hoardling3D.exe"
Name: "{autodesktop}\Hoardling3D"; Filename: "{app}\Hoardling3D.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Hoardling3D.exe"; Description: "{cm:LaunchProgram,Hoardling3D}"; Flags: nowait postinstall skipifsilent
