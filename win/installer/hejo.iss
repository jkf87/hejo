; 해조 윈도우 설치 파일 (Inno Setup 6). 규격: PACKAGE_CONTRACT.md 1·9절.
; 사용자 단위 설치(관리자 권한 없음): %LOCALAPPDATA%\Programs\hejo
; 만들기: win\release.ps1 이 묶음 폴더를 만든 뒤 ISCC.exe /DStage=<묶음 폴더> /DOut=<출력 폴더> [/DSetupTest] 로 부른다.
; 서명은 없다. 처음 실행할 때 SmartScreen 이 「Windows의 PC 보호」 창을 띄운다(docs\WINDOWS_INSTALL.md).

#ifndef Stage
  #error "Stage 를 주세요: ISCC /DStage=..."
#endif
#ifndef Out
  #define Out "."
#endif
#define AppVer "0.3.0-beta11"
#define AppVerNum "0.3.0.11"

#ifdef SetupTest
  ; 시험 설치: 다른 AppId·설치 폴더·설정 폴더(hejo-setuptest). 지금 쓰는 해조와 섞이지 않는다.
  #define AppName "hejo-setuptest"
  #define AppKey "hejo-setuptest"
  #define OldKey "openskydive-setuptest"
  #define AppGuid "{{8B0E6F2C-5D4A-4C55-9A3E-0D2C7A61F7B2}"
  #define OutName "hejo-" + AppVer + "-setuptest-setup"
#else
  #define AppName "해조"
  #define AppKey "hejo"
  #define OldKey "openskydive"
  #define AppGuid "{{4C1F2A9E-7B3D-4E8A-B6C5-2F9D0E1A3B47}"
  #define OutName "hejo-" + AppVer + "-setup"
#endif

[Setup]
AppId={#AppGuid}
AppName={#AppName}
AppVersion={#AppVer}
AppVerName={#AppName} {#AppVer}
AppPublisher=해조 (개인 프로젝트)
VersionInfoProductName={#AppName}
VersionInfoVersion={#AppVerNum}
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#AppKey}
; 같은 AppId의 이전 설치 경로를 유지한다. 기존 제거 기록과 파일을 한 자리에서 관리한다.
UsePreviousAppDir=yes
UsePreviousGroup=no
UsePreviousTasks=no
DisableDirPage=auto
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
UninstallDisplayName={#AppName} {#AppVer}
UninstallDisplayIcon={app}\hejo-win.exe
; 설치 파일 아이콘: 앱 아이콘과 같은 그림(hejo-win.exe --make-icon 이 그림)
SetupIconFile=..\app\hejo.ico
OutputDir={#Out}
OutputBaseFilename={#OutName}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; 실행 중이면 PrepareToInstall에서 안내한다. 사용자 대신 끝내지 않는다.
CloseApplications=no
RestartApplications=no
SetupLogging=yes

[Languages]
Name: "ko"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
; 로그인 때 켜기: 기본 꺼짐
Name: "autostart"; Description: "Windows에 로그인할 때 {#AppName} 켜기"; Flags: unchecked; Check: not HasAutostart

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\{#AppName}\{#AppName}"; Filename: "{app}\hejo-win.exe"; WorkingDir: "{app}"
Name: "{userprograms}\{#AppName}\라이선스 목록"; Filename: "{app}\THIRD_PARTY_LICENSES.txt"
Name: "{userprograms}\{#AppName}\{#AppName} 제거"; Filename: "{uninstallexe}"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#AppKey}"; \
  ValueData: """{app}\hejo-win.exe"""; Check: WantAutostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\hejo-win.exe"; Description: "{#AppName} 켜기"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 앱이 켠 브레인이 남긴 캐시. 설정 폴더(%LOCALAPPDATA%\{#AppKey})는 아래 [Code] 에서 묻고 지운다.
; 묶음 파이썬·브레인·음성 폴더는 통째로 지운다(파이썬이 실행 중에 만든 __pycache__ 가 남아 설치 폴더가 남지 않게).
; 설치 폴더 밖(설정 폴더)은 건드리지 않는다.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\brain"
Type: filesandordirs; Name: "{app}\voice"
Type: dirifempty; Name: "{app}"

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';
var
  UpgradeOldFiles: Boolean;

{ 이전에 고른 설치 옵션이 Windows에서 나중에 지운 Run 값을 되살리지 않게 한다.
  실제 값이 없을 때만 새로 켤지 묻는다. 정식판과 시험판은 서로의 값을 읽거나 지우지 않는다. }
function HasAutostart: Boolean;
begin
  Result := RegValueExists(HKCU, RunKey, '{#OldKey}') or
            RegValueExists(HKCU, RunKey, '{#AppKey}');
end;

function WantAutostart: Boolean;
begin
  Result := HasAutostart or WizardIsTaskSelected('autostart');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Locator, Services, Apps: Variant;
  PreviousDir: String;
begin
  Result := '';
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Services := Locator.ConnectServer('.', 'root\CIMV2');
    Apps := Services.ExecQuery('SELECT Name FROM Win32_Process WHERE Name = ''openskydive-win.exe'' OR Name = ''hejo-win.exe''');
    if Apps.Count > 0 then
    begin
      Result := '해조 또는 옛 앱이 켜져 있습니다. 알림 영역에서 앱을 먼저 끝낸 뒤 다시 시도해 주세요.';
      Exit;
    end;
  except
    Result := '앱이 실행 중인지 확인하지 못했습니다. Windows 관리 도구(WMI)를 확인한 뒤 다시 시도해 주세요.';
    Exit;
  end;

  { 명시적으로 다른 설치 폴더를 고른 경우 그 안의 파일을 옛 설치로 간주하지 않는다. }
  UpgradeOldFiles :=
    RegQueryStringValue(HKCU, ExpandConstant('Software\Microsoft\Windows\CurrentVersion\Uninstall\{#AppGuid}_is1'),
                        'InstallLocation', PreviousDir) and
    (CompareText(AddBackslash(PreviousDir), AddBackslash(ExpandConstant('{app}'))) = 0) and
    FileExists(ExpandConstant('{app}\openskydive-win.exe'));
end;

{ 새 파일과 등록 값이 설치된 뒤에만 옛 항목을 정리한다. }
procedure CurStepChanged(CurStep: TSetupStep);
var
  Command, Menu: String;
begin
  if CurStep <> ssPostInstall then Exit;
  if RegValueExists(HKCU, RunKey, '{#OldKey}') and
     RegQueryStringValue(HKCU, RunKey, '{#AppKey}', Command) and
     (Command = ExpandConstant('"{app}\hejo-win.exe"')) then
    RegDeleteValue(HKCU, RunKey, '{#OldKey}');

  if not UpgradeOldFiles then Exit;
  DeleteFile(ExpandConstant('{app}\openskydive-win.exe'));
  DeleteFile(ExpandConstant('{app}\openskydive-win.dll'));
  DeleteFile(ExpandConstant('{app}\openskydive-win.deps.json'));
  DeleteFile(ExpandConstant('{app}\openskydive-win.runtimeconfig.json'));
  DelTree(ExpandConstant('{app}\brain\openskydive'), True, True, True);
  DeleteFile(ExpandConstant('{app}\voice\openskydive_voice.py'));
  DeleteFile(ExpandConstant('{app}\voice\win\openskydive_voice_win.py'));
  DelTree(ExpandConstant('{app}\voice\__pycache__\openskydive_voice.*.pyc'), False, True, False);
  DelTree(ExpandConstant('{app}\voice\win\__pycache__\openskydive_voice_win.*.pyc'), False, True, False);
  Menu := ExpandConstant('{userprograms}\{#OldKey}');
  DeleteFile(Menu + '\{#OldKey}.lnk');
  DeleteFile(Menu + '\라이선스 목록.lnk');
  DeleteFile(Menu + '\{#OldKey} 제거.lnk');
  RemoveDir(Menu);  { 사용자가 넣은 파일이 있으면 폴더를 남긴다. }
end;

function SupportDir(): String;
begin
  Result := ExpandConstant('{localappdata}\{#AppKey}');
end;

{ 제거할 때 설정·기록·받은 모델을 지울지 묻는다. 조용한 제거(/SILENT·/VERYSILENT)는 묻지 않고 남긴다.
  지우는 곳은 이 앱의 설정 폴더 하나뿐이다. murdic 폴더는 건드리지 않는다. }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  d: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    d := SupportDir();
    if DirExists(d) then
      if SuppressibleMsgBox('설정·기록·받은 모델도 지울까요?' + #13#10 + #13#10 + d + #13#10 + #13#10 +
                            '「아니요」를 누르면 남겨 두고, 다시 설치하면 이어서 씁니다.',
                            mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
        DelTree(d, True, True, True);
  end;
end;
