; 气象数智协作系统卸载向导（Inno Setup 7）
; 由 scripts/build_installer.py 编译为 发布\安装程序\气象数智协作系统卸载程序.exe，
; 并随主安装程序部署到安装目录；开始菜单的“卸载 气象数智协作系统”指向它。
; 与安装程序使用同一现代向导样式与中文字体设置，不读写注册表。
; 卸载前关闭正在运行的程序；默认删除系统文件、快捷方式，保留用户数据（runtime）、
; 数据集（data）、安装程序副本与清理程序；可选“清理用户数据”模式会删除除安装程序
; 副本与清理程序之外的全部内容；卸载程序自身在流程结束后删除。

#ifndef SourceRoot
  #define SourceRoot ".."
#endif

#ifndef AppVersion
  #define AppVersion "0.8.1"
#endif

#define AppName "气象数智协作系统"
#define AppDirName "MET@Phoenix-Snow"
#define AppExe "气象数智协作系统.exe"
#define InstallerName "气象数智协作系统安装程序.exe"
#define UninstallerName "气象数智协作系统卸载程序.exe"
#define CleanerName "气象数智协作系统清理程序.exe"

[Setup]
; 使用独立 AppId，避免与安装程序混用；不写注册表，也不生成 Inno 自带 unins000。
AppId={{C4E1A6D2-7B3F-4D8E-9A51-2F6C8B0E7D93}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=MET@Phoenix-Snow
VersionInfoVersion={#AppVersion}.0
VersionInfoProductVersion={#AppVersion}.0
VersionInfoDescription=气象数智协作系统卸载向导
DefaultDirName={autopf}\{#AppDirName}
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableWelcomePage=no
DisableReadyPage=yes
AllowNoIcons=yes
PrivilegesRequired=admin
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
OutputBaseFilename=气象数智协作系统卸载程序
WizardStyle=modern
SetupLogging=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Messages]
; 与安装程序保持同样的向导版式，只把“安装”语义替换为“卸载”。
SetupAppTitle=卸载
SetupWindowTitle=卸载 - %1
WelcomeLabel1=欢迎使用 [name] 卸载向导
WelcomeLabel2=即将从您的计算机中卸载 [name/ver]。%n%n卸载前会先关闭正在运行的程序，并删除系统文件。%n%n下一步可选择是否一并清理用户数据与数据集；安装程序副本与清理程序会保留。
ClickNext=点击“下一步”继续，或点击“取消”退出卸载程序。
InstallingLabel=卸载程序正在从您的计算机中移除 [name]，请稍候。
FinishedHeadingLabel=完成 [name] 卸载向导

[Files]
; 本卸载向导不安装任何文件；用一个永不执行的占位项满足 Inno 的节结构要求。
Source: "{#SourceRoot}\README.md"; DestDir: "{app}"; Flags: ignoreversion; Check: Never

[Code]
const
  ReparsePointAttr = $0400;

var
  TargetDir: String;
  Found: Boolean;
  CleanData: Boolean;
  KeepDesktop: Boolean;
  DataOptionPage: TInputOptionWizardPage;

function TrimTrailingSlash(const Value: String): String;
begin
  Result := Trim(Value);
  while (Length(Result) > 3) and ((Result[Length(Result)] = '\') or (Result[Length(Result)] = '/')) do
    SetLength(Result, Length(Result) - 1);
end;

function Never(): Boolean;
begin
  Result := False;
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

function IsWindowsDirectory(const Dir: String): Boolean;
var
  S: String;
begin
  S := LowerCase(AddBackslash(TrimTrailingSlash(Dir)));
  Result := Pos(':\windows', S) > 0;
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
    (N = 'applications') or (N = 'temp') or (N = 'tmp') or
    (N = 'appdata') or (N = 'local') or (N = 'roaming') or
    (N = 'user') or (N = 'users') or (N = '公共') or (N = '公用') or
    (N = '软件') or (N = '程序') or (N = '应用') or (N = '应用程序') or
    (N = '软件安装') or (N = '安装目录') or (N = '桌面') or
    (N = '下载') or (N = '文档') or (N = '用户');
end;

function StartsWith(const Prefix, Value: String): Boolean;
begin
  Result := (Prefix <> '') and (Pos(Prefix, Value) = 1);
end;

function IsAncestorOfSpecial(const Dir: String): Boolean;
var
  D: String;
begin
  D := LowerCase(AddBackslash(TrimTrailingSlash(Dir)));
  Result :=
    StartsWith(D, LowerCase(AddBackslash(ExpandConstant('{userdocs}')))) or
    StartsWith(D, LowerCase(AddBackslash(ExpandConstant('{userdesktop}')))) or
    StartsWith(D, LowerCase(AddBackslash(ExpandConstant('{userpf}')))) or
    StartsWith(D, LowerCase(AddBackslash(ExpandConstant('{localappdata}')))) or
    StartsWith(D, LowerCase(AddBackslash(ExpandConstant('{userappdata}')))) or
    StartsWith(D, LowerCase(AddBackslash(ExpandConstant('{commonpf}')))) or
    StartsWith(D, LowerCase(AddBackslash(ExpandConstant('{commonappdata}')))) or
    StartsWith(D, LowerCase(AddBackslash(ExpandConstant('{win}'))));
end;

function HasReparseAttr(const Dir: String): Boolean;
var
  Rec: TFindRec;
begin
  Result := False;
  if FindFirst(TrimTrailingSlash(Dir), Rec) then
  begin
    try
      Result := (Rec.Attributes and ReparsePointAttr) <> 0;
    finally
      FindClose(Rec);
    end;
  end;
end;

function IsSafeCleanDir(const Dir: String): Boolean;
begin
  Result := (Dir <> '') and
    not IsDriveRoot(Dir) and
    not IsWindowsDirectory(Dir) and
    not IsGenericFolder(LeafName(Dir)) and
    not IsAncestorOfSpecial(Dir) and
    not HasReparseAttr(Dir);
end;

function IsInstalledDir(const Dir: String): Boolean;
begin
  Result := (Dir <> '') and
    (FileExists(AddBackslash(Dir) + '{#AppExe}') or DirExists(AddBackslash(Dir) + 'backend'));
end;

function ResolveInstalledDir(): String;
begin
  { 卸载程序固定在安装目录中运行，安装位置由自身所在目录决定，不查询注册表。 }
  Result := TrimTrailingSlash(ExtractFileDir(ExpandConstant('{srcexe}')));
  if not IsInstalledDir(Result) then
    Result := '';
end;

procedure StopRunningApp(const Dir: String);
var
  ResultCode: Integer;
  Script: String;
begin
  Log('MET uninstaller: stopping running app under ' + Dir);
  { 只结束可执行文件路径位于安装目录内的进程（启动器 exe、.venv 下的 python 主服务等），
    不按映像名全盘结束，避免误杀其他目录中正在运行的实例。 }
  Script :=
    'Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {' +
    ' $_.ExecutablePath -and $_.ExecutablePath.StartsWith(''' + Dir + ''', [System.StringComparison]::OrdinalIgnoreCase)' +
    ' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }';
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -ExecutionPolicy Bypass -Command "' + Script + '"', '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode);
  Sleep(800);
  Log('MET uninstaller: app stopped');
end;

function DeleteTreeEntry(const Sub: String; const IsDir: Boolean): Boolean;
var
  SearchRec: TFindRec;
  Child: String;
  ResultCode: Integer;
begin
  Result := True;
  if IsDir then
  begin
    if HasReparseAttr(Sub) then
    begin
      { 重解析点（junction / 符号链接）只删除链接本身，绝不递归进入目标目录。 }
      if not RemoveDir(Sub) then
      begin
        Log('MET uninstaller: failed to remove reparse point ' + Sub);
        Result := False;
      end;
      Exit;
    end;
    if not FindFirst(AddBackslash(Sub) + '*', SearchRec) then
    begin
      RemoveDir(Sub);
      Exit;
    end;
    try
      repeat
        if (SearchRec.Name <> '.') and (SearchRec.Name <> '..') then
        begin
          Child := AddBackslash(Sub) + SearchRec.Name;
          if not DeleteTreeEntry(Child, (SearchRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) then
            Result := False;
        end;
      until not FindNext(SearchRec);
    finally
      FindClose(SearchRec);
    end;
    if not RemoveDir(Sub) then
    begin
      Exec(ExpandConstant('{sys}\attrib.exe'), '-R -H -S "' + Sub + '"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
      if not RemoveDir(Sub) then
      begin
        Result := False;
        Log('MET uninstaller: directory not removed ' + Sub);
      end;
    end;
  end
  else if not DeleteFile(Sub) then
  begin
    Exec(ExpandConstant('{sys}\attrib.exe'), '-R -H -S "' + Sub + '"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    if not DeleteFile(Sub) then
    begin
      Result := False;
      Log('MET uninstaller: failed to delete ' + Sub);
    end;
  end;
end;

function RemoveTree(const Path: String): Boolean;
begin
  Result := DeleteTreeEntry(Path, True);
end;

function SameName(const A, B: String): Boolean;
begin
  Result := CompareText(A, B) = 0;
end;

procedure RemoveRootContents(const Base: String);
var
  SearchRec: TFindRec;
  Sub: String;
  Name: String;
begin
  if not FindFirst(AddBackslash(Base) + '*', SearchRec) then
    Exit;
  try
    repeat
      if (SearchRec.Name <> '.') and (SearchRec.Name <> '..') then
      begin
        Name := SearchRec.Name;
        { 清理模式：除安装程序副本、清理程序与正在运行的卸载程序自身外，全部删除。 }
        if not (SameName(Name, '{#InstallerName}') or SameName(Name, '{#CleanerName}') or
           SameName(Name, '{#UninstallerName}')) then
        begin
          Sub := AddBackslash(Base) + Name;
          DeleteTreeEntry(Sub, (SearchRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0);
        end;
      end;
    until not FindNext(SearchRec);
  finally
    FindClose(SearchRec);
  end;
end;

function CleanRequestedByParam(): Boolean;
var
  Value: String;
begin
  Value := LowerCase(Trim(ExpandConstant('{param:CLEANDATA|}')));
  Result := (Value = '1') or (Value = 'true') or (Value = 'yes') or (Value = 'all');
end;

function Bool01(const Value: Boolean): String;
begin
  if Value then
    Result := '1'
  else
    Result := '0';
end;

procedure InitializeWizard();
begin
  Found := False;
  TargetDir := ResolveInstalledDir();
  CleanData := CleanRequestedByParam();
  KeepDesktop := (LowerCase(Trim(ExpandConstant('{param:KEEPDESKTOP|0}'))) = '1');
  DataOptionPage := CreateInputOptionPage(wpWelcome,
    '用户数据', '选择如何处理用户数据与数据集',
    '卸载程序会删除系统文件与快捷方式。您可以选择是否一并清理用户数据（runtime）与数据集（data）；安装程序副本与清理程序会保留。',
    True, False);
  DataOptionPage.Add('保留用户数据与数据集（推荐）');
  DataOptionPage.Add('清理全部用户数据与数据集（除安装程序副本与清理程序外全部删除）');
  if CleanData then
    DataOptionPage.Values[1] := True
  else
    DataOptionPage.Values[0] := True;
  Log('MET uninstaller: ready, target=' + TargetDir + ' clean=' + Bool01(CleanData) +
    ' keepdesktop=' + Bool01(KeepDesktop));
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Dir: String;
  ModeText: String;
begin
  Result := True;
  { 静默卸载（/VERYSILENT）不弹交互确认：CleanData 在 InitializeWizard 中已由 /CLEANDATA 参数决定。 }
  if WizardSilent then
    Exit;
  if CurPageID = wpWelcome then
  begin
    Dir := ResolveInstalledDir();
    if Dir = '' then
    begin
      MsgBox(
        '未找到已安装的 {#AppName}（缺少主程序或 backend 目录）。' + #13#10 +
        '请把本卸载向导放在安装目录中运行。',
        mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if not IsSafeCleanDir(Dir) then
      Log('MET uninstaller: warning, directory is not safe for full clean: ' + Dir);
    TargetDir := Dir;
    Exit;
  end;
  if CurPageID = DataOptionPage.ID then
  begin
    if not WizardSilent then
      CleanData := DataOptionPage.Values[1];
    if CleanData and not IsSafeCleanDir(TargetDir) then
    begin
      MsgBox(
        '当前目录不适合“清理全部用户数据”：' + #13#10 + '  ' + TargetDir + #13#10#13#10 +
        '为避免误删，请改选“保留用户数据与数据集”，' + #13#10 +
        '或把程序移动到专属子目录后再卸载。',
        mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if CleanData then
      ModeText := '将一并清理用户数据（runtime）与数据集（data），除安装程序副本与清理程序外全部删除。'
    else
      ModeText := '将保留用户数据（runtime）、数据集（data）、安装程序副本与清理程序。';
    if MsgBox(
      '确定要卸载 {#AppName} 吗？' + #13#10#13#10 +
      '安装目录：' + #13#10 + '  ' + TargetDir + #13#10#13#10 +
      '卸载前会先关闭正在运行的程序，然后删除系统文件、快捷方式与卸载程序自身；' + #13#10 +
      ModeText + #13#10 +
      '点击“是”开始卸载；点击“否”返回。',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
    begin
      Result := False;
      Exit;
    end;
    Log('MET uninstaller: confirmed ' + TargetDir + ' clean=' + Bool01(CleanData));
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Base: String;
  GroupDir: String;
begin
  if CurStep = ssInstall then
  begin
    if TargetDir = '' then
      TargetDir := ResolveInstalledDir();
    if IsInstalledDir(TargetDir) then
    begin
      Found := True;
      Base := AddBackslash(TargetDir);
      Log('MET uninstaller: deleting files in ' + TargetDir + ' clean=' + Bool01(CleanData));
      StopRunningApp(Base);
      { 只删除受管系统文件；用户数据（runtime）、数据集（data）、安装程序副本不在此列。 }
      RemoveTree(Base + '.venv');
      RemoveTree(Base + 'backend');
      RemoveTree(Base + 'backup');
      RemoveTree(Base + 'docs');
      RemoveTree(Base + 'scripts');
      DeleteFile(Base + 'README.md');
      DeleteFile(Base + '气象数智协作系统.exe');
      if CleanData then
      begin
        { 清理模式：删除除安装程序副本、清理程序与运行中的卸载程序自身之外的全部内容。 }
        RemoveRootContents(TargetDir);
        Log('MET uninstaller: user data and extra files removed in ' + TargetDir);
      end;
      Log('MET uninstaller: system files removed in ' + TargetDir);
    end
    else
      Log('MET uninstaller: target is not an installation, nothing removed: ' + TargetDir);
  end
  else if CurStep = ssPostInstall then
  begin
    if Found then
    begin
      Base := AddBackslash(TargetDir);
      { 运行中的 exe 无法立即删除，真正的自删在 DeinitializeSetup 中延迟执行。 }
      DeleteFile(Base + '{#UninstallerName}');
      GroupDir := ExpandConstant('{autoprograms}') + '\{#AppName}';
      DeleteFile(GroupDir + '\{#AppName}.lnk');
      DeleteFile(GroupDir + '\卸载 {#AppName}.lnk');
      RemoveDir(GroupDir);
      { 更新流程传入 /KEEPDESKTOP=1 时保留桌面快捷方式，由安装程序按用户勾选情况决定是否重建。 }
      if not KeepDesktop then
        DeleteFile(ExpandConstant('{autodesktop}') + '\{#AppName}.lnk');
      Log('MET uninstaller: completed, kept installer copy and cleaner in ' + TargetDir);
    end;
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  ResultCode: Integer;
begin
  if CurPageID = wpFinished then
  begin
    if Found then
    begin
      WizardForm.FinishedHeadingLabel.Caption := '卸载完成';
      if CleanData then
        WizardForm.FinishedLabel.Caption :=
          '系统文件、快捷方式、用户数据、数据集与卸载向导自身已删除。' + #13#10 +
          '安装程序副本与清理程序已保留；如需彻底清除剩余文件并删除文件夹，请运行清理程序。'
      else
        WizardForm.FinishedLabel.Caption :=
          '系统文件、快捷方式与卸载向导自身已删除。' + #13#10 +
          '数据集、知识库、配置与用户数据（runtime 目录）、安装程序副本与清理程序已保留，已为您打开安装目录，是否删除由您决定。';
      if not WizardSilent then
        Exec(ExpandConstant('{win}\explorer.exe'), '"' + TargetDir + '"', '', SW_SHOWNORMAL, ewNoWait, ResultCode);
    end
    else
    begin
      WizardForm.FinishedHeadingLabel.Caption := '未执行卸载';
      WizardForm.FinishedLabel.Caption := '未找到已安装的 {#AppName}，没有删除任何文件。';
    end;
  end;
end;

procedure DeinitializeSetup();
var
  ResultCode: Integer;
begin
  { 向导进程退出后由独立 cmd 延迟删除卸载程序 exe 自身（运行中无法直接删除）。 }
  if Found then
    Exec(ExpandConstant('{cmd}'),
      '/C ping -n 3 127.0.0.1 >NUL & del /F /Q "' + ExpandConstant('{srcexe}') + '"',
      '', SW_HIDE, ewNoWait, ResultCode);
end;
