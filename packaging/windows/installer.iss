; Inno Setup script for the Chess Mistake Coach Windows installer.
; Built by build.ps1, which first puts the packaged program in
; dist\Chess Mistake Coach\ and passes /DAppVersion=x.y.z.
;
; Installs for the current user only (no administrator rights needed), into
; %LOCALAPPDATA%\Programs\Chess Mistake Coach. Your games and settings live
; elsewhere (%LOCALAPPDATA%\Chess Mistake Coach) and are kept on uninstall.

#define AppName "Chess Mistake Coach"
#define AppExe "Chess Mistake Coach.exe"
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
; Never change AppId: it's how a newer installer recognises an older install.
AppId={{6F0B7C9E-3A57-4B7E-9D2C-5C1E0F6A9B41}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Chess Mistake Coach
AppPublisherURL=https://github.com/vincvloo/Chess-Mistake-Coach
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=ChessMistakeCoach-Setup-{#AppVersion}
SetupIconFile=..\..\chess_mistake_coach\web\static\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Close a running copy before replacing its files.
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Put a shortcut on the desktop"; GroupDescription: "Shortcuts:"

[InstallDelete]
; An upgrade replaces the program's libraries wholesale, so none from an
; older version linger.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\stockfish"

[Files]
Source: "..\..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; Comment: "Start Chess Mistake Coach"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Comment: "Start Chess Mistake Coach"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start Chess Mistake Coach now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; Stop a running copy so its files can be removed.
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM ""{#AppExe}"" /T"; Flags: runhidden; RunOnceId: "StopApp"
