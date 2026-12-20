; 气象数智协作系统清理程序（Inno Setup 7）
; 由 scripts/build_installer.py 编译为 气象数智协作系统清理程序.exe 并部署到安装目录。
; 用于最终清理：删除程序所在目录中的全部内容（系统程序、数据集、知识库、用户数据、
; 安装程序、卸载程序与清理程序自身），并在退出后删除空文件夹本身。
; 安全约束：只作用于自身所在目录；拒绝盘符根、Windows 目录、通用/用户敏感目录、
; 重解析点（junction/符号链接）目录以及没有安装标记的目录；删除时遇到重解析点只删
; 链接本身，不递归进入目标目录，确保同级目录与链接目标不被越界清理。不读写注册表。

#ifdef SourceRoot
#else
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
AppId={{E2B8D4C6-5F71-4A90-9C3E-7D6A1B2C3E4F}
AppName={#AppName} 清理程序
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion} 清理程序
AppPublisher=MET@Phoenix-Snow
VersionInfoVersion={#AppVersion}.0
VersionInfoProductVersion={#AppVersion}.0
VersionInfoDescription=气象数智协作系统清理程序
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
OutputBaseFilename=气象数智协作系统清理程序
WizardStyle=modern
SetupLogging=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Messages]
SetupAppTitle=清理
SetupWindowTitle=清理 - %1
WelcomeLabel1=欢迎使用 [name] 清理程序
WelcomeLabel2=即将删除 [name/ver] 目录中的全部内容：系统程序、数据集、知识库、用户数据、安装程序、卸载程序，并在退出后删除该文件夹本身。%n%n此操作不可恢复。%n%n点击“下一步”继续，或点击“取消”退出清理程序。
ClickNext=点击“下一步”继续，或点击“取消”退出清理程序。
InstallingLabel=清理程序正在删除目录中的全部内容，请稍候。
FinishedHeadingLabel=完成 [name] 清理程序

[Files]
; 本清理程序不安装任何文件；用永不执行的占位项满足 Inno 的节结构要求。
Source: "{#SourceRoot}\README.md"; DestDir: "{app}"; Flags: ignoreversion; Check: Never

[Code]
const
  ReparsePointAttr = $0400;

var
  TargetDir: String;
  Ready: Boolean;
  Confirmed: Boolean;
  Cleaned: Boolean;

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
    (N = 'user') or (N = '公共') or (N = '公用') or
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

function HasReparseAttr(const Path: String): Boolean;
var
  Rec: TFindRec;
begin
  Result := False;
  if FindFirst(TrimTrailingSlash(Path), Rec) then
  begin
    try
      Result := (Rec.Attributes and ReparsePointAttr) <> 0;
    finally
      FindClose(Rec);
    end;
  end;
end;

function HasInstallMarker(const Dir: String): Boolean;
var
  Base: String;
begin
  Base := AddBackslash(Dir);
  Result :=
    FileExists(Base + '{#AppExe}') or
    DirExists(Base + 'backend') or
    DirExists(Base + '.venv') or
    FileExists(Base + '{#InstallerName}') or
    FileExists(Base + '{#UninstallerName}');
end;

function IsSafeCleanDir(const Dir: String): Boolean;
begin
  Result := (Dir <> '') and
    not IsDriveRoot(Dir) and
    not IsWindowsDirectory(Dir) and
    not IsGenericFolder(LeafName(Dir)) and
    not IsAncestorOfSpecial(Dir) and
    not HasReparseAttr(Dir) and
    HasInstallMarker(Dir);
end;

procedure StopRunningApp(const Dir: String);
var
  ResultCode: Integer;
  Script: String;
begin
  Log('MET cleaner: stopping running app under ' + Dir);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM "' + '{#AppExe}' + '"', '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM "' + '{#UninstallerName}' + '"', '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode);
  Script := 'Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Id -ne $PID -and $_.Path -and ($_.Path -like "' + Dir + '*") -and ($_.ProcessName -notlike "气象数智协作系统清理程序*") } | Stop-Process -Force -ErrorAction SilentlyContinue';
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -ExecutionPolicy Bypass -Command "' + Script + '"', '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode);
  Sleep(800);
  Log('MET cleaner: app stopped');
end;

function DeleteOne(const Sub: String): Boolean;
var
  ResultCode: Integer;
begin
  Result := DeleteFile(Sub);
  if not Result then
  begin
    Exec(ExpandConstant('{sys}\attrib.exe'), '-R -H -S "' + Sub + '"', '', SW_HIDE,
      ewWaitUntilTerminated, ResultCode);
    Result := DeleteFile(Sub);
  end;
  if not Result then
    Log('MET cleaner: failed to delete file ' + Sub);
end;

function RemoveTree(const Path: String): Boolean;
var
  SearchRec: TFindRec;
  Child: String;
  IsDir: Boolean;
  ResultCode: Integer;
begin
  Result := True;
  if HasReparseAttr(Path) then
  begin
    { 重解析点（junction / 符号链接）只删除链接本身，绝不递归进入目标目录。 }
    if not RemoveDir(Path) then
    begin
      Log('MET cleaner: failed to remove reparse point ' + Path);
      Result := False;
    end;
    Exit;
  end;
  if DirExists(Path) then
  begin
    if FindFirst(AddBackslash(Path) + '*', SearchRec) then
    begin
      try
        repeat
          if (SearchRec.Name <> '.') and (SearchRec.Name <> '..') then
          begin
            Child := AddBackslash(Path) + SearchRec.Name;
            IsDir := (SearchRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0;
            if IsDir then
            begin
              if not RemoveTree(Child) then
                Result := False;
            end
            else if not DeleteOne(Child) then
              Result := False;
          end;
        until not FindNext(SearchRec);
      finally
        FindClose(SearchRec);
      end;
    end;
    if not RemoveDir(Path) then
    begin
      Exec(ExpandConstant('{sys}\attrib.exe'), '-R -H -S "' + Path + '"', '', SW_HIDE,
        ewWaitUntilTerminated, ResultCode);
      if not RemoveDir(Path) then
      begin
        Result := False;
        Log('MET cleaner: directory not removed ' + Path);
      end;
    end;
  end
  else if not DeleteOne(Path) then
    Result := False;
end;

procedure RemoveAllInRoot(const Base: String);
var
  SearchRec: TFindRec;
  Child: String;
  Name: String;
  IsDir: Boolean;
begin
  if not FindFirst(AddBackslash(Base) + '*', SearchRec) then
    Exit;
  try
    repeat
      if (SearchRec.Name <> '.') and (SearchRec.Name <> '..') then
      begin
        Name := SearchRec.Name;
        { 清理程序自身仍在运行：跳过自身 exe，退出后由 DeinitializeSetup 延迟删除。 }
        if CompareText(Name, '{#CleanerName}') <> 0 then
        begin
          Child := AddBackslash(Base) + Name;
          IsDir := (SearchRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0;
          if IsDir then
          begin
            if not RemoveTree(Child) then
              Log('MET cleaner: leftover directory ' + Child);
          end
          else if not DeleteOne(Child) then
            Log('MET cleaner: leftover file ' + Child);
        end;
      end;
    until not FindNext(SearchRec);
  finally
    FindClose(SearchRec);
  end;
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  TargetDir := TrimTrailingSlash(ExtractFileDir(ExpandConstant('{srcexe}')));
  Ready := False;
  Confirmed := False;
  Cleaned := False;
  if not IsSafeCleanDir(TargetDir) then
  begin
    Log('MET cleaner: refused unsafe or unmarked directory: ' + TargetDir);
    if not WizardSilent then
      MsgBox(
        '清理程序拒绝在当前目录运行，未删除任何文件：' + #13#10 + '  ' + TargetDir + #13#10#13#10 +
        '清理程序只能清理自身所在的产品安装目录，且该目录必须包含安装标记；' + #13#10 +
        '磁盘根目录、Windows/用户敏感目录、通用文件夹、链接目录以及缺少安装标记的目录都会被拒绝。',
        mbError, MB_OK);
    Result := False;
    Exit;
  end;
  Ready := True;
  Confirmed := WizardSilent;
  Log('MET cleaner: ready, target=' + TargetDir);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  { 静默清理（/VERYSILENT）不弹交互确认：Confirmed 已在 InitializeSetup 中置为 True。 }
  if WizardSilent then
    Exit;
  if CurPageID <> wpWelcome then
    Exit;
  if not Ready or not IsSafeCleanDir(TargetDir) then
  begin
    Result := False;
    Exit;
  end;
  if MsgBox(
    '确定要清理以下目录吗？' + #13#10 + '  ' + TargetDir + #13#10#13#10 +
    '将删除该目录内的全部内容：系统程序、数据集、知识库、用户数据、安装程序、' + #13#10 +
    '卸载程序与清理程序自身，并在结束后删除该文件夹本身。' + #13#10#13#10 +
    '此操作不可恢复；同级目录与链接目标不会被删除。' + #13#10 +
    '点击“是”开始清理；点击“否”退出。',
    mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
  begin
    Result := False;
    Exit;
  end;
  Confirmed := True;
  Log('MET cleaner: confirmed ' + TargetDir);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Base: String;
  GroupDir: String;
begin
  if CurStep = ssInstall then
  begin
    if not Ready or not Confirmed then
    begin
      Log('MET cleaner: not ready or not confirmed, nothing removed');
      Exit;
    end;
    if not IsSafeCleanDir(TargetDir) then
    begin
      Log('MET cleaner: target became unsafe, nothing removed: ' + TargetDir);
      Exit;
    end;
    Base := AddBackslash(TargetDir);
    Log('MET cleaner: deleting all contents in ' + TargetDir);
    StopRunningApp(Base);
    RemoveAllInRoot(TargetDir);
    GroupDir := ExpandConstant('{autoprograms}') + '\{#AppName}';
    DeleteFile(GroupDir + '\{#AppName}.lnk');
    DeleteFile(GroupDir + '\卸载 {#AppName}.lnk');
    RemoveDir(GroupDir);
    DeleteFile(ExpandConstant('{autodesktop}') + '\{#AppName}.lnk');
    Cleaned := True;
    Log('MET cleaner: contents removed, directory will be deleted after exit');
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpFinished then
  begin
    if Cleaned then
    begin
      WizardForm.FinishedHeadingLabel.Caption := '清理完成';
      WizardForm.FinishedLabel.Caption :=
        '目录中的全部内容已删除；清理程序自身与空文件夹将在退出后自动删除。' + #13#10 +
        '同级目录与链接目标没有改动。';
    end
    else
    begin
      WizardForm.FinishedHeadingLabel.Caption := '未执行清理';
      WizardForm.FinishedLabel.Caption := '未找到受支持的安装目录，没有删除任何文件。';
    end;
  end;
end;

procedure DeinitializeSetup();
var
  ResultCode: Integer;
  Base: String;
begin
  { 退出后由独立 cmd 延迟删除清理程序 exe 自身并删除空文件夹（不含 /S，绝不递归删内容）。 }
  if Cleaned then
  begin
    Base := TrimTrailingSlash(TargetDir);
    Exec(ExpandConstant('{cmd}'),
      '/C ping -n 3 127.0.0.1 >NUL & del /F /Q "' + ExpandConstant('{srcexe}') +
      '" & ping -n 3 127.0.0.1 >NUL & rmdir "' + Base + '" & ping -n 2 127.0.0.1 >NUL & rmdir "' + Base + '"',
      ExpandConstant('{sys}'), SW_HIDE, ewNoWait, ResultCode);
  end;
end;
