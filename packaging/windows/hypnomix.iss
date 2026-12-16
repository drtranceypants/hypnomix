; Inno Setup script for the Windows installer. Built by packaging\windows\build.ps1, which passes
; AppVersion, SourceDir (the staged app: python\, bin\ffmpeg.exe, launcher.pyw, hypnomix.ico) and OutDir.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef OutputBase
  #define OutputBase "Hypnomix-0.0.0-windows-x64-setup"
#endif
#ifndef Edition
  #define Edition "standalone"
#endif
#if Edition == "daw"
  #define AppBrand "HypnoDAW"
  #define AppHomeURL "https://hypnodaw.bradfieldenterprises.org"
#else
  #define AppBrand "HypnoMix"
  #define AppHomeURL "https://hypnomix.bradfieldenterprises.org"
#endif

[Setup]
AppId={{7E3B5C1A-5A0B-4F7E-9C59-8A1F2B6D4E21}
AppName={#AppBrand}
AppVersion={#AppVersion}
AppPublisher=Dr. Trance
AppPublisherURL={#AppHomeURL}
AppSupportURL=https://github.com/drtranceypants/hypnomix/issues
DefaultDirName={localappdata}\Programs\Hypnomix
DefaultGroupName={#AppBrand}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
MinVersion=10.0.17763
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutDir}
OutputBaseFilename={#OutputBase}
SetupIconFile={#SourceDir}\hypnomix.ico
UninstallDisplayIcon={app}\hypnomix.ico
LicenseFile={#SourceDir}\LICENSE.txt
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no
#if Edition == "daw"
; the [Registry] section below names HypnoDAW as the program for .ardour sessions: Explorer is told to look again
ChangesAssociations=yes
#endif
#ifdef SIGN
SignTool=signtool
SignedUninstaller=yes
#endif

[Tasks]
Name: "desktopicon"; Description: "Make a desktop shortcut"; Flags: unchecked
#if Edition == "daw"
Name: "live"; Description: "Also set up Ableton Live (copy the AbletonOSC remote script into Live's User Library)"; Flags: unchecked
#else
Name: "live"; Description: "Set up Ableton Live (copy the AbletonOSC remote script into Live's User Library)"
#endif

[InstallDelete]
; an upgrade replaces the whole Python tree and any bundled engine tree, so stale files never linger
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\engine"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppBrand}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\hypnomix.ico"
Name: "{group}\Quit {#AppBrand}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher.pyw"" --stop"; WorkingDir: "{app}"; IconFilename: "{app}\hypnomix.ico"
Name: "{userdesktop}\{#AppBrand}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\hypnomix.ico"; Tasks: desktopicon

[Registry]
; HypnoDAW opens its sessions (.ardour) from Explorer: a double-click, "Open with" and a file dropped on the shortcut all
; start launcher.pyw with the file's path ("%1"), which opens that session (the Mac app does the same in
; application(_:open:)). Per-user keys (HKCU\Software\Classes), because the installer never asks for administrator
; rights (PrivilegesRequired=lowest). The plug-in suite's installer has no engine, so it registers nothing.
#if Edition == "daw"
Root: HKCU; Subkey: "Software\Classes\.ardour"; ValueType: string; ValueName: ""; ValueData: "HypnoDAW.Session"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\.ardour\OpenWithProgids"; ValueType: string; ValueName: "HypnoDAW.Session"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\HypnoDAW.Session"; ValueType: string; ValueName: ""; ValueData: "HypnoDAW Session"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\HypnoDAW.Session\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\hypnomix.ico,0"
Root: HKCU; Subkey: "Software\Classes\HypnoDAW.Session\shell\open"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "HypnoDAW"
Root: HKCU; Subkey: "Software\Classes\HypnoDAW.Session\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\python\pythonw.exe"" ""{app}\launcher.pyw"" ""%1"""
#endif

[Run]
Filename: "{app}\python\python.exe"; Parameters: "-m hypnomix.cli install"; StatusMsg: "Setting up Ableton Live…"; Flags: runhidden; Tasks: live
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher.pyw"""; Description: "Open {#AppBrand} now"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher.pyw"" --stop --force"; Flags: runhidden; RunOnceId: "StopServer"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\engine"

[Code]
// stop a running copy before files are replaced on an upgrade
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
  StopArgs: String;
begin
  if FileExists(ExpandConstant('{app}\launcher.pyw')) then
  begin
    StopArgs := '"' + ExpandConstant('{app}\launcher.pyw') + '" --stop';
    if WizardSilent() then
      StopArgs := StopArgs + ' --force';
    Exec(ExpandConstant('{app}\python\pythonw.exe'), StopArgs, '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
  Result := '';
end;
