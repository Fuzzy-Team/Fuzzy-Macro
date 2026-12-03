; The Windows installer, built by build.ps1 with Inno Setup 6. It installs for the current user
; only, so it needs no administrator rights, and adds Start menu and optional desktop shortcuts.
; Uninstalling keeps the macro's settings and files in %LOCALAPPDATA%\Fuzzy Macro.
;
; build.ps1 passes AppDir (the built "Fuzzy Macro" folder), Icon, Version and OutputDir.

[Setup]
AppId={{515F0822-E0EA-4A0F-8A53-ADBD22A8EE65}
AppName=Fuzzy Macro
AppVersion={#Version}
AppPublisher=Fuzzy Team
DefaultDirName={autopf}\Fuzzy Macro
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile={#Icon}
UninstallDisplayIcon={app}\Fuzzy Macro.exe
OutputDir={#OutputDir}
OutputBaseFilename=Fuzzy-Macro-{#Version}-Windows-x64-Setup
Compression=lzma2
SolidCompression=yes

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; An update replaces the bundled Python whole, so libraries a newer version dropped don't linger
Type: filesandordirs; Name: "{app}\app"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Fuzzy Macro"; Filename: "{app}\Fuzzy Macro.exe"
Name: "{autodesktop}\Fuzzy Macro"; Filename: "{app}\Fuzzy Macro.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Fuzzy Macro.exe"; Description: "{cm:LaunchProgram,Fuzzy Macro}"; Flags: nowait postinstall skipifsilent
