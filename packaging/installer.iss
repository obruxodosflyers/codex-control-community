#define AppName "Codex Control Community"
#define AppVersion "0.1.0-beta.1"
#define AppExe "CodexControl.exe"

[Setup]
AppId={{7CF1DD9B-B93D-4CF2-8B79-3EF79ABDC87B}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Bruxo Dev
AppPublisherURL=https://github.com/obruxodosflyers
DefaultDirName={localappdata}\Programs\CodexControl
DefaultGroupName=Codex Control
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=CodexControl-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE
UninstallDisplayIcon={app}\{#AppExe}
SetupIconFile=..\src\codex_control\app.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; GroupDescription: "Atalhos:"; Flags: unchecked
Name: "autostart"; Description: "Iniciar o Codex Control com o Windows"; GroupDescription: "Inicialização:"; Flags: unchecked

[Files]
Source: "..\dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"
Source: "..\LICENSE"; DestDir: "{app}"
Source: "..\PRIVACY.md"; DestDir: "{app}"
Source: "..\SECURITY.md"; DestDir: "{app}"
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"
Source: "..\licenses\QuotaCrew-LICENSE.txt"; DestDir: "{app}\licenses"
Source: "..\licenses\Inter-OFL.txt"; DestDir: "{app}\licenses"

[Icons]
Name: "{group}\Codex Control"; Filename: "{app}\{#AppExe}"
Name: "{group}\Encerrar Codex Control"; Filename: "{app}\{#AppExe}"; Parameters: "stop"
Name: "{autodesktop}\Codex Control"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Parameters: "install"; Tasks: autostart; Flags: runhidden
Filename: "{app}\{#AppExe}"; Description: "Abrir Codex Control"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\{#AppExe}"; Parameters: "stop"; Flags: runhidden; RunOnceId: "StopCodexControl"
Filename: "{app}\{#AppExe}"; Parameters: "remove"; Flags: runhidden; RunOnceId: "RemoveAutostart"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
function InitializeUninstall(): Boolean;
begin
  Result := True;
end;
