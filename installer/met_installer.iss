; 气象数智协作系统 Windows 离线安装程序（Inno Setup 7）
; 构建入口：scripts\build-installer.ps1。安装包只携带公开数据与受管程序文件，
; 不携带 runtime 下的数据库、私有上传、备份、模型和日志。
; 若目标目录已有旧版本，安装按“更新”处理：检测程序是否在运行并弹窗确认，
; 先调用独立卸载程序静默卸载旧版（保留 runtime/data 等用户数据），再安装新版。

#ifndef StageDir
  #error StageDir is required (run scripts/build-installer.ps1)
#endif

#ifndef UninstallerExe
  #error UninstallerExe is required (run scripts/build-installer.ps1)
#endif

#ifndef CleanerExe
  #error CleanerExe is required (run scripts/build-installer.ps1)
#endif

#ifndef SourceRoot
  #define SourceRoot ".."
#endif

#ifndef AppVersion
#define AppVersion "0.8.1"
#endif

#define AppName "气象数智协作系统"
#define AppDirName "MET@Phoenix-Snow"
#define AppExe "气象数智协作系统.exe"
#define UninstallerName "气象数智协作系统卸载程序.exe"
#define CleanerName "气象数智协作系统清理程序.exe"

[Setup]
; AppId 固定，升级时沿用同一安装身份；不写卸载注册表项，也不生成 Inno 自带 unins000.exe，
; 卸载由随包部署的独立卸载程序承担。
AppId={{B7D28F5F-5AA3-4C45-BD5F-46B31AA2A6F8}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=MET@Phoenix-Snow
VersionInfoVersion={#AppVersion}.0
VersionInfoProductVersion={#AppVersion}.0
VersionInfoDescription=气象数智协作系统离线安装程序
DefaultDirName={autopf}\{#AppDirName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableWelcomePage=no
AllowNoIcons=yes
PrivilegesRequired=admin
; 正常双击走标准 Windows 管理员确认；自动化可显式 /CURRENTUSER 安装到可写测试目录。
PrivilegesRequiredOverridesAllowed=commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile={#SourceRoot}\backend\frontend\logo.ico
CreateUninstallRegKey=no
Uninstallable=no
UsePreviousAppDir=no
UsePreviousGroup=no
UsePreviousTasks=no
UsePreviousSetupType=no
UsePreviousLanguage=no
Compression=lzma2/ultra64
SolidCompression=yes
OutputDir=output
OutputBaseFilename=气象数智协作系统安装程序
WizardStyle=modern
SetupLogging=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: unchecked

[Dirs]
; 应用需要写 runtime（数据库/备份/自愈），同时启动器自检可能恢复受管代码。
Name: "{app}"; Permissions: users-modify
Name: "{app}\runtime"; Permissions: users-modify

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#UninstallerExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#CleanerExe}"; DestDir: "{app}"; Flags: ignoreversion

[InstallDelete]
; 旧版本曾携带合成测试样例；新版不再分发，覆盖安装时一并清理旧样例文件。
Type: filesandordirs; Name: "{app}\data\public\synthetic-demo"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{group}\卸载 {#AppName}"; Filename: "{app}\{#UninstallerName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Description: "启动 {#AppName}"; Flags: nowait postinstall skipifsilent runascurrentuser

[Code]
var
  HadDesktopShortcut: Boolean;

function Bool01(const Value: Boolean): String;
begin
  if Value then
    Result := '1'
  else
    Result := '0';
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  { 记录安装前是否已有桌面快捷方式：旧版卸载器不识别 /KEEPDESKTOP，更新后需要时补建。 }
  HadDesktopShortcut := FileExists(ExpandConstant('{autodesktop}') + '\{#AppName}.lnk');
  Log('MET update: desktop shortcut before install=' + Bool01(HadDesktopShortcut));
end;

function WriteTempScript(const FileName, Body: String): String;
var
  Path: String;
begin
  Path := AddBackslash(ExpandConstant('{tmp}')) + FileName;
  if not SaveStringToFile(Path, Body, False) then
  begin
    Log('MET update: failed to write temp script ' + Path);
    Result := '';
  end
  else
    Result := Path;
end;

function RunTempScript(const ScriptPath, Args: String): Integer;
var
  ResultCode: Integer;
begin
  Result := -1;
  if Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + ScriptPath + '"' + Args,
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    Result := ResultCode
  else
    Log('MET update: failed to launch PowerShell for ' + ScriptPath);
end;

function PsSingleQuoted(const Value: String): String;
var
  I: Integer;
  S: String;
begin
  S := '';
  for I := 1 to Length(Value) do
  begin
    if Value[I] = '''' then
      S := S + ''''''
    else
      S := S + Value[I];
  end;
  Result := '''' + S + '''';
end;

procedure EnsureDesktopShortcut();
var
  ScriptPath: String;
  Code: Integer;
begin
  ScriptPath := WriteTempScript('met_restore_desktop.ps1',
    '$ws = New-Object -ComObject WScript.Shell;' + #13#10 +
    '$sc = $ws.CreateShortcut(' + PsSingleQuoted(ExpandConstant('{autodesktop}') + '\{#AppName}.lnk') + ');' + #13#10 +
    '$sc.TargetPath = ' + PsSingleQuoted(ExpandConstant('{app}\{#AppExe}')) + ';' + #13#10 +
    '$sc.WorkingDirectory = ' + PsSingleQuoted(ExpandConstant('{app}')) + ';' + #13#10 +
    '$sc.Save()');
  if ScriptPath = '' then
    Exit;
  Code := RunTempScript(ScriptPath, '');
  Log('MET update: desktop shortcut restore script exit=' + IntToStr(Code));
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  CopyPath: String;
begin
  if CurStep = ssPostInstall then
  begin
    { 在安装目录保留一份安装程序副本，供日后重装/修复使用。 }
    CopyPath := AddBackslash(ExpandConstant('{app}')) + '气象数智协作系统安装程序.exe';
    if not CopyFile(ExpandConstant('{srcexe}'), CopyPath, False) then
    begin
      DeleteFile(CopyPath);
      if not CopyFile(ExpandConstant('{srcexe}'), CopyPath, False) then
        Log('MET installer: failed to keep installer copy at ' + CopyPath);
    end;
    if HadDesktopShortcut and (not FileExists(ExpandConstant('{autodesktop}') + '\{#AppName}.lnk')) then
    begin
      Log('MET update: desktop shortcut missing after update, restoring');
      EnsureDesktopShortcut();
    end;
  end;
end;

function TrimTrailingSlash(const Value: String): String;
begin
  Result := Trim(Value);
  while (Length(Result) > 3) and ((Result[Length(Result)] = '\') or (Result[Length(Result)] = '/')) do
    SetLength(Result, Length(Result) - 1);
end;

function LeafName(const Dir: String): String;
var
  S: String;
  I: Integer;
begin
  S := TrimTrailingSlash(Dir);
  I := Length(S);
  while (I > 0) and (S[I] <> '\') and (S[I] <> '/') do
    I := I - 1;
  Result := Copy(S, I + 1, Length(S) - I);
end;

function IsDriveRoot(const Dir: String): Boolean;
var
  S: String;
begin
  S := TrimTrailingSlash(Dir);
  Result := (Length(S) = 3) and (S[2] = ':') and ((S[3] = '\') or (S[3] = '/'));
end;

function IsGenericFolder(const Name: String): Boolean;
var
  N: String;
begin
  N := LowerCase(Trim(Name));
  Result :=
    (N = 'software') or (N = 'programs') or (N = 'program files') or
    (N = 'program files (x86)') or (N = 'programdata') or (N = 'windows') or
    (N = 'system32') or (N = 'users') or (N = 'documents') or
    (N = 'desktop') or (N = 'downloads') or (N = 'apps') or
    (N = 'applications') or (N = '软件') or (N = '程序') or
    (N = '应用') or (N = '应用程序') or (N = '软件安装') or
    (N = '安装目录');
end;

function IsWindowsDirectory(const Dir: String): Boolean;
var
  S: String;
begin
  S := LowerCase(AddBackslash(TrimTrailingSlash(Dir)));
  Result := Pos(':\windows', S) > 0;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Dir: String;
  Suggested: String;
  MessageText: String;
begin
  Result := True;
  if CurPageID <> wpSelectDir then
    Exit;

  Dir := TrimTrailingSlash(WizardDirValue);
  Suggested := AddBackslash(Dir) + '{#AppDirName}';
  Log('MET path check: evaluating ' + Dir);
  MessageText := '';

  if IsDriveRoot(Dir) then
  begin
    MessageText :=
      '您把安装位置选成了磁盘根目录：' + #13#10 + '  ' + Dir + #13#10#13#10 +
      '直接安装到根目录会让程序文件夹与其它文件混在一起。' + #13#10 +
      '建议使用专属子目录：' + #13#10 + '  ' + Suggested + #13#10#13#10 +
      '点击“是”仍按当前根目录继续安装；' + #13#10 +
      '点击“否”返回修改安装位置。';
  end
  else if IsGenericFolder(LeafName(Dir)) then
  begin
    MessageText :=
      '当前目录只是一个通用文件夹，还没有专属的产品子目录：' + #13#10 + '  ' + Dir + #13#10#13#10 +
      '这与同类软件的安装习惯不同，直接混放也不利于以后辨认和卸载。' + #13#10 +
      '建议的完整路径：' + #13#10 + '  ' + Suggested + #13#10#13#10 +
      '点击“是”仍按当前路径继续安装；' + #13#10 +
      '点击“否”返回修改安装位置。';
  end
  else if IsWindowsDirectory(Dir) then
  begin
    MessageText :=
      '当前安装位置位于 Windows 系统目录内，不建议把应用装在这里：' + #13#10 + '  ' + Dir + #13#10#13#10 +
      '建议另选专属目录，例如：D:\Software\{#AppDirName}' + #13#10#13#10 +
      '点击“是”仍按当前路径继续安装；' + #13#10 +
      '点击“否”返回修改安装位置。';
  end;

  if MessageText <> '' then
  begin
    Log('MET path check: confirmation requested for ' + Dir);
    if MsgBox(MessageText, mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      Log('MET path check: user confirmed ' + Dir)
    else
    begin
      Log('MET path check: user returned to change ' + Dir);
      Result := False;
    end;
  end
  else
    Log('MET path check: accepted ' + Dir);
end;

function IsInstalledDir(const Dir: String): Boolean;
begin
  Result := (Dir <> '') and
    (FileExists(AddBackslash(Dir) + '{#AppExe}') or DirExists(AddBackslash(Dir) + 'backend'));
end;

function AppIsRunning(const Dir: String): Boolean;
var
  ScriptPath: String;
  Code: Integer;
begin
  Result := False;
  { 只统计可执行文件位于安装目录内的进程（启动器 exe、.venv 下的 python），
    不按映像名全盘判断，避免被其他目录中的同名实例干扰。 }
  ScriptPath := WriteTempScript('met_check_app_running.ps1',
    '$root = [System.IO.Path]::GetFullPath($args[0]).TrimEnd(''\'');' + #13#10 +
    '$prefix = $root + ''\'';' + #13#10 +
    '$hits = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {' + #13#10 +
    '  $_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)' + #13#10 +
    '});' + #13#10 +
    'if ($hits.Count -gt 0) { exit 10 } else { exit 0 }');
  if ScriptPath = '' then
    Exit;
  Code := RunTempScript(ScriptPath, ' "' + TrimTrailingSlash(Dir) + '"');
  Result := (Code = 10);
  Log('MET update: running check ' + TrimTrailingSlash(Dir) + ' exit=' + IntToStr(Code));
end;

procedure StopRunningAppForUpdate(const Dir: String);
var
  ScriptPath: String;
  Code: Integer;
begin
  Log('MET update: stopping running app under ' + Dir);
  ScriptPath := WriteTempScript('met_stop_app_for_update.ps1',
    '$root = [System.IO.Path]::GetFullPath($args[0]).TrimEnd(''\'');' + #13#10 +
    '$prefix = $root + ''\'';' + #13#10 +
    'Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {' + #13#10 +
    '  $_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)' + #13#10 +
    '} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }');
  if ScriptPath <> '' then
  begin
    Code := RunTempScript(ScriptPath, ' "' + TrimTrailingSlash(Dir) + '"');
    Log('MET update: stop script exit=' + IntToStr(Code));
  end;
  Sleep(800);
end;

function RunUninstallerForUpdate(const Dir: String): Boolean;
var
  Uninstaller: String;
  Args: String;
  ResultCode: Integer;
  I: Integer;
begin
  Result := False;
  Uninstaller := AddBackslash(Dir) + '{#UninstallerName}';
  if not FileExists(Uninstaller) then
  begin
    { 极旧的安装或卸载器被删：先关闭旧程序，再由安装程序直接覆盖安装。 }
    Log('MET update: uninstaller missing at ' + Uninstaller + ', fallback to in-place overwrite');
    StopRunningAppForUpdate(Dir);
    Result := True;
    Exit;
  end;
  { 静默卸载并保留用户数据（runtime/data），/KEEPDESKTOP=1 让卸载器保留桌面快捷方式
    （是否创建仍按本次“附加任务”的勾选）。 }
  { /CURRENTUSER：以当前用户权限运行，避免非提权安装器（/CURRENTUSER 安装）调用它时再次触发提权握手导致 Exec 提前返回 -1。 }
  Args := '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLEANDATA=0 /KEEPDESKTOP=1 /CURRENTUSER';
  Log('MET update: running uninstaller ' + Uninstaller + ' ' + Args);
  StopRunningAppForUpdate(Dir);
  if not Exec(Uninstaller, Args, Dir, SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    Log('MET update: failed to start uninstaller');
    Exit;
  end;
  Log('MET update: uninstaller process exited with code ' + IntToStr(ResultCode));
  { Inno 的卸载程序进程可能在真实卸载仍在收尾时返回非 0（实测 /CURRENTUSER 静默返回 -1），
    因此以“旧卸载程序是否已完成自删”作为完成判据，而不是只看退出码。
    旧卸载器会在退出后用 ping + del 延迟删除自身；等它删完再继续，避免把随后
    复制进目录的新卸载程序删掉。 }
  for I := 1 to 150 do
  begin
    if not FileExists(Uninstaller) then
      Break;
    Sleep(200);
  end;
  if FileExists(Uninstaller) then
  begin
    if (ResultCode = 0) and DeleteFile(Uninstaller) then
      Log('MET update: old uninstaller did not self-delete, removed directly')
    else
    begin
      Log('MET update: old uninstaller did not finish (code ' + IntToStr(ResultCode) + ')');
      Exit;
    end;
  end;
  Log('MET update: old uninstaller finished and removed itself');
  Sleep(300);
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Dir: String;
  Running: Boolean;
  MessageText: String;
begin
  Result := '';
  NeedsRestart := False;
  Dir := TrimTrailingSlash(ExpandConstant('{app}'));
  if not IsInstalledDir(Dir) then
    Exit;
  Running := AppIsRunning(Dir);
  Log('MET update: existing installation at ' + Dir + ' running=' + Bool01(Running));
  if not WizardSilent then
  begin
    if Running then
      MessageText :=
        '检测到 {#AppName} 正在运行，且已安装旧版本。' + #13#10#13#10 +
        '更新前需要先关闭正在运行的程序，再卸载旧版本并安装新版本。' + #13#10 +
        '卸载时会保留用户数据（runtime：数据库、上传文件、知识库、配置等）与数据集（data）。' + #13#10#13#10 +
        '点击“是”立即关闭程序并继续更新；' + #13#10 +
        '点击“否”取消更新（不会关闭程序，也不改动现有安装）。'
    else
      MessageText :=
        '检测到已安装 {#AppName}。' + #13#10#13#10 +
        '本次将按“更新”处理：先卸载旧版本，再安装新版本。' + #13#10 +
        '卸载时会保留用户数据（runtime：数据库、上传文件、知识库、配置等）与数据集（data）。' + #13#10#13#10 +
        '点击“是”继续更新；点击“否”取消，现有安装保持不变。';
    if MsgBox(MessageText, mbConfirmation, MB_YESNO or MB_DEFBUTTON1) <> IDYES then
    begin
      Log('MET update: cancelled by user');
      Result := '已取消更新，现有安装未做改动。';
      Exit;
    end;
  end;
  Log('MET update: confirmed, uninstalling old version then installing new version');
  WizardForm.StatusLabel.Caption := '正在关闭旧程序并卸载旧版本（保留用户数据）…';
  if not RunUninstallerForUpdate(Dir) then
  begin
    Result := '卸载旧版本失败，请先手动退出程序后重试。';
    Exit;
  end;
  WizardForm.StatusLabel.Caption := '正在安装新版本…';
end;
