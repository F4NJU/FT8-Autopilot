; Compile after build-integrated.ps1 with Inno Setup 6.
; Both defines come from the single version source in
; src/wsjtx_autopilot/__init__.py; use packaging\release.ps1 or pass them by hand:
;   ISCC.exe /DAppSourceDir="...\dist\FT8-AutoPilot" /DAppVersion=1.0.4 packaging\FT8-AutoPilot.iss

#ifndef AppSourceDir
  #error AppSourceDir must point to dist\FT8-AutoPilot
#endif
#ifndef AppVersion
  #error AppVersion must be supplied from src\wsjtx_autopilot\__init__.py
#endif

[Setup]
AppId={{F8C1E36B-D6B9-40A2-A9D0-76B0C2AB89B8}
AppName=FT8 AutoPilot
AppVersion={#AppVersion}
AppPublisher=F4NJU
DefaultDirName={autopf}\FT8-AutoPilot
DefaultGroupName=FT8 AutoPilot
UsePreviousGroup=no
UsePreviousAppDir=yes
VersionInfoDescription=FT8 AutoPilot
VersionInfoProductName=FT8 AutoPilot
VersionInfoVersion={#AppVersion}
OutputDir=..\dist
OutputBaseFilename=FT8-AutoPilot-Setup
Compression=lzma2/ultra64
SolidCompression=yes
LicenseFile=..\LICENSE
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\FT8-AutoPilot.exe

[InstallDelete]
; Only retire files from an earlier installation of this AppId in the same folder.
Type: files; Name: "{autoprograms}\WSJTX AutoPilot.lnk"; Check: UpgradingLegacyInstallation
Type: files; Name: "{autodesktop}\WSJTX AutoPilot.lnk"; Check: UpgradingLegacyInstallation
Type: files; Name: "{app}\WSJTX-AutoPilot.exe"; Check: UpgradingLegacyInstallation

[Files]
Source: "{#AppSourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\FT8 AutoPilot"; Filename: "{app}\FT8-AutoPilot.exe"
Name: "{autodesktop}\FT8 AutoPilot"; Filename: "{app}\FT8-AutoPilot.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le bureau"; Flags: unchecked

[Run]
Filename: "{app}\FT8-AutoPilot.exe"; Parameters: "{code:RestartParameters}"; Description: "Lancer FT8 AutoPilot"; Flags: nowait

[Code]
function RestartParameters(Param: String): String;
var
  SourceDir: String;
begin
  Result := '--installed-to={#AppVersion}';
  if not WizardSilent then
    Exit;
  { Older clients use the same silent installer from either profile folder. }
  SourceDir := ExpandConstant('{src}');
  if (ExpandConstant('{param:FT8UPDATE|0}') = '1') or
     (CompareText(SourceDir, ExpandConstant('{localappdata}\FT8-AutoPilot\updates')) = 0) or
     (CompareText(SourceDir, ExpandConstant('{localappdata}\WSJTX-AutoPilot\updates')) = 0) then
    Result := '--updated-to={#AppVersion}';
end;

function UpgradingLegacyInstallation: Boolean;
var
  PreviousDir: String;
begin
  Result := RegQueryStringValue(HKA,
    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{F8C1E36B-D6B9-40A2-A9D0-76B0C2AB89B8}_is1',
    'InstallLocation', PreviousDir) and
    (CompareText(RemoveBackslashUnlessRoot(PreviousDir), ExpandConstant('{app}')) = 0) and
    FileExists(ExpandConstant('{app}\WSJTX-AutoPilot.exe'));
end;
