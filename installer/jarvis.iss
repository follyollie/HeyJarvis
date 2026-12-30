; turns the exe into JarvisSetup.exe. build.py runs this for you

[Setup]
; windows uses this id to tell an update from a new app, so don't change it
AppId={{6E1F0C59-3B0B-4B7C-9C57-2F7A5D0E8A41}
AppName=Jarvis
AppVersion={#Version}
AppVerName=Jarvis {#Version}
VersionInfoVersion={#Version}
; just for you, so it never asks for an admin password
PrivilegesRequired=lowest
DefaultDirName={autopf}\Jarvis
; one page with a tick box, that's it
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
WizardStyle=modern dynamic
SetupIconFile=..\build\jarvis.ico
WizardImageFile=..\build\side.png
WizardImageFileDynamicDark=..\build\side.png
WizardSmallImageFile=..\build\top.png
WizardSmallImageFileDynamicDark=..\build\top.png
UninstallDisplayIcon={app}\Jarvis.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; we close the old one ourselves, see the bottom
CloseApplications=no
Compression=lzma2/ultra64
SolidCompression=yes
OutputDir=..\dist
OutputBaseFilename=JarvisSetup

[Tasks]
Name: startup; Description: "Start Jarvis with Windows"

[InstallDelete]
; leftovers from the version you had before
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licenses"
Type: files; Name: "{userstartup}\Jarvis.lnk"

[Files]
Source: "..\dist\Jarvis\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Jarvis"; Filename: "{app}\Jarvis.exe"; Comment: "Hey Jarvis, for Claude"
Name: "{userstartup}\Jarvis"; Filename: "{app}\Jarvis.exe"; Comment: "Hey Jarvis, for Claude"; Tasks: startup

[Run]
Filename: "{app}\Jarvis.exe"; Description: "Start Jarvis now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\Jarvis.exe"; Parameters: "--quit"; RunOnceId: "quit"

[UninstallDelete]
; the menu can turn this one on too, so always check for it
Type: files; Name: "{userstartup}\Jarvis.lnk"
; settings and the log
Type: filesandordirs; Name: "{localappdata}\Jarvis"

[Messages]
WizardSelectTasks=Hey Jarvis, for Claude
SelectTasksDesc=Say "Hey Jarvis" and Claude picks up.
SelectTasksLabel2=Jarvis sits by the clock and listens for its name. All of that stays on this PC, nothing gets recorded or sent.
FinishedHeadingLabel=Jarvis is ready
FinishedLabel=Say "Hey Jarvis" to talk to Claude. Ctrl+Alt+J works too.%n%nLook for the round J by the clock. It might be hiding behind the little arrow. Right click it for the settings.%n%nNever used voice mode in Claude? Start it by hand once first, so it can ask for your mic.
FinishedLabelNoIcons=Say "Hey Jarvis" to talk to Claude. Ctrl+Alt+J works too.
ClickFinish=

[Code]
function AssocQueryString(Flags, What: Integer; Link: String; Extra, Answer: Integer; var Size: Cardinal): Integer;
  external 'AssocQueryStringW@shlwapi.dll stdcall';

function InitializeSetup: Boolean;
var
  Size: Cardinal;
begin
  Result := True;
  Size := 0;
  // asks windows which app opens claude:// links, below 0 means none
  if AssocQueryString($1000, 4, 'claude', 0, 0, Size) < 0 then
    SuppressibleMsgBox('Jarvis needs the Claude desktop app, and I can''t find it on this PC.' + #13#10#13#10 +
      'You can keep going, then get Claude from claude.ai/download', mbInformation, MB_OK, IDOK);
end;

procedure CurPageChanged(Page: Integer);
begin
  if Page <> wpSelectTasks then
    exit;
  // there's no page after this one, so next really means install
  WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall);
  // updating? then the tick box starts out the way you have it now
  if FileExists(ExpandConstant('{app}\Jarvis.exe')) then
    if FileExists(ExpandConstant('{userstartup}\Jarvis.lnk')) then
      WizardSelectTasks('startup')
    else
      WizardSelectTasks('!startup');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  // close the one that's running so its files can be replaced
  if FileExists(ExpandConstant('{app}\Jarvis.exe')) then
    Exec(ExpandConstant('{app}\Jarvis.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
