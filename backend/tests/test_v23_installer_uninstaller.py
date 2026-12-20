"""v2.3 安装与卸载：标准安装向导 + 独立卸载程序 + 清理程序。

卸载程序与安装程序使用同一现代向导样式与中文语言；不读写注册表；
卸载前关闭正在运行的程序，默认删除受管系统文件与快捷方式，保留数据集（data）、
用户数据（runtime）、安装程序副本与清理程序，并可在选项页勾选“清理全部用户数据
与数据集”；卸载程序自身在流程结束后删除 exe。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_installer_keeps_standard_wizard_and_has_no_mode_page():
    text = _read("installer/met_installer.iss")
    assert "DisableWelcomePage=no" in text
    assert "CreateInputOptionPage" not in text
    assert "ModePage" not in text
    assert "RemoveManagedSystemFiles" not in text
    assert "NextButtonClick" in text
    assert "MET path check" in text


def test_installer_deploys_standalone_uninstaller_and_keeps_installer_copy():
    text = _read("installer/met_installer.iss")
    assert "UninstallerExe" in text
    assert 'Source: "{#UninstallerExe}"; DestDir: "{app}"; Flags: ignoreversion' in text
    assert 'Name: "{group}\\卸载 {#AppName}"; Filename: "{app}\\{#UninstallerName}"' in text
    assert "Uninstallable=no" in text
    assert "{uninstallexe}" not in text
    assert "CopyFile(ExpandConstant('{srcexe}'), CopyPath, False)" in text
    assert "气象数智协作系统安装程序.exe" in text
    assert "CleanerExe" in text
    assert 'Source: "{#CleanerExe}"; DestDir: "{app}"; Flags: ignoreversion' in text


def test_uninstaller_uses_same_modern_wizard_ui_and_no_registry():
    text = _read("installer/met_uninstaller.iss")
    installer = _read("installer/met_installer.iss")
    assert "WizardStyle=modern" in text
    assert "WizardStyle=modern" in installer
    assert 'MessagesFile: "compiler:Languages\\ChineseSimplified.isl"' in text
    assert 'MessagesFile: "compiler:Languages\\ChineseSimplified.isl"' in installer
    assert "DisableWelcomePage=no" in text
    assert "DisableDirPage=yes" in text
    # 文案走 [Messages] 的标准版式，不用代码改写欢迎页控件
    assert "[Messages]" in text
    assert "WelcomeLabel1.Caption :=" not in text
    assert "WelcomeLabel2.Caption :=" not in text
    # 不读写注册表（不引用任何注册表 API 或根键）
    assert "[Registry]" not in text
    for token in ("RegQuery", "RegWrite", "RegDelete", "RegKeyExists", "HKCU", "HKLM"):
        assert token not in text


def test_uninstaller_stops_running_app_before_removing_files():
    text = _read("installer/met_uninstaller.iss")
    code = text.split("[Code]", 1)[1]
    assert "function NextButtonClick" in code
    assert "确定要卸载 {#AppName} 吗？" in text
    assert "StopRunningApp(" in code
    assert "Win32_Process" in code
    assert "Stop-Process" in code
    assert "taskkill" not in code
    assert code.index("StopRunningApp(Base)") < code.index("RemoveTree(Base + '.venv')")


def test_installer_treats_existing_install_as_update_and_uninstalls_first():
    text = _read("installer/met_installer.iss")
    code = text.split("[Code]", 1)[1]
    assert "function PrepareToInstall(var NeedsRestart: Boolean): String;" in code
    assert "function AppIsRunning(" in code
    assert "function RunUninstallerForUpdate(" in code
    assert "procedure StopRunningAppForUpdate(" in code
    assert "Win32_Process" in code
    assert "StartsWith($prefix" in code
    assert "检测到 {#AppName} 正在运行" in text
    assert "更新前需要先关闭正在运行的程序，再卸载旧版本并安装新版本" in text
    assert "保留用户数据（runtime：数据库、上传文件、知识库、配置等）与数据集（data）" in text
    assert "本次将按“更新”处理：先卸载旧版本，再安装新版本" in text
    assert "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLEANDATA=0 /KEEPDESKTOP=1" in code
    assert "/CURRENTUSER" in code
    assert "uninstaller process exited with code" in code
    assert "old uninstaller finished and removed itself" in code
    assert "if not IsInstalledDir(Dir) then" in code
    assert "if not RunUninstallerForUpdate(Dir) then" in code
    assert "WizardSilent" in code
    assert "已取消更新，现有安装未做改动。" in code
    assert "卸载旧版本失败，请先手动退出程序后重试。" in code
    assert "taskkill" not in code
    assert "function InitializeSetup(): Boolean;" in code
    assert "HadDesktopShortcut" in code
    assert "procedure EnsureDesktopShortcut();" in code
    assert "旧版卸载器不识别 /KEEPDESKTOP" in text
    # PrepareToInstall 由 Inno 在复制文件前调用：先卸载旧版，再安装新版
    assert "MET update: confirmed, uninstalling old version then installing new version" in code


def test_uninstaller_keeps_desktop_shortcut_during_update_and_stops_only_target_dir():
    text = _read("installer/met_uninstaller.iss")
    assert "KeepDesktop" in text
    assert "KEEPDESKTOP" in text
    assert "if not KeepDesktop then" in text
    stop = text.split("procedure StopRunningApp", 1)[1].split("function DeleteTreeEntry", 1)[0]
    assert "Win32_Process" in stop
    assert "Stop-Process" in stop
    assert "taskkill" not in stop


def test_uninstaller_removes_system_files_and_keeps_data_and_installer_copy():
    text = _read("installer/met_uninstaller.iss")
    for line in (
        "RemoveTree(Base + '.venv');",
        "RemoveTree(Base + 'backend');",
        "RemoveTree(Base + 'backup');",
        "RemoveTree(Base + 'docs');",
        "RemoveTree(Base + 'scripts');",
        "DeleteFile(Base + 'README.md');",
        "DeleteFile(Base + '气象数智协作系统.exe');",
    ):
        assert line in text
    # 保留数据集与用户数据（data / runtime），不删安装程序副本
    assert "RemoveTree(Base + 'data')" not in text
    assert "RemoveTree(Base + 'runtime')" not in text
    code = text.split("[Code]", 1)[1]
    for line in code.splitlines():
        if any(tok in line for tok in ("RemoveTree(", "DeleteFile(")):
            assert "runtime" not in line
            assert "安装程序" not in line
    assert "DeleteFile(Base + '{#UninstallerName}')" in text
    # 可选清理模式：选项页 + 静默参数 + 递归删除（保留安装程序副本与清理程序）
    assert "TInputOptionWizardPage" in text
    assert "DataOptionPage" in text
    assert "CLEANDATA" in text
    assert "RemoveRootContents" in text
    assert "SameName(Name, '{#InstallerName}')" in text
    assert "SameName(Name, '{#CleanerName}')" in text
    assert "数据集、知识库、配置与用户数据（runtime 目录）、安装程序副本与清理程序已保留" in text
    # 静默卸载不得被交互确认框阻塞
    next_btn = code.split("function NextButtonClick", 1)[1]
    assert "if WizardSilent then" in next_btn


def test_uninstaller_removes_shortcuts_and_reports_result():
    text = _read("installer/met_uninstaller.iss")
    assert "GroupDir := ExpandConstant('{autoprograms}') + '\\{#AppName}';" in text
    assert "DeleteFile(GroupDir + '\\{#AppName}.lnk');" in text
    assert "DeleteFile(GroupDir + '\\卸载 {#AppName}.lnk');" in text
    assert "DeleteFile(ExpandConstant('{autodesktop}') + '\\{#AppName}.lnk');" in text
    assert "RemoveDir(GroupDir);" in text
    assert "卸载完成" in text
    assert "未执行卸载" in text
    assert "explorer.exe" in text


def test_uninstaller_deletes_itself_after_the_flow_finishes():
    text = _read("installer/met_uninstaller.iss")
    assert "procedure DeinitializeSetup();" in text
    assert "del /F /Q" in text
    assert "ping -n 3 127.0.0.1" in text
    assert "ewNoWait" in text


def test_cleaner_script_guards_and_silent_mode():
    text = _read("installer/met_cleaner.iss")
    assert "气象数智协作系统清理程序" in text
    assert "ReparsePointAttr = $0400;" in text
    assert "HasReparseAttr" in text
    assert "RemoveAllInRoot" in text
    assert "IsSafeCleanDir" in text
    assert "Confirm" in text
    next_btn = text.split("function NextButtonClick", 1)[1]
    assert "if WizardSilent then" in next_btn


def test_build_script_compiles_uninstaller_first_and_passes_it_to_installer():
    script = _read("scripts/build_installer.py")
    assert "met_uninstaller.iss" in script
    assert "def build_uninstaller(" in script
    assert "uninstaller = build_uninstaller(iscc)" in script
    assert 'f"/DUninstallerExe={uninstaller}"' in script
    assert script.index("uninstaller = build_uninstaller(iscc)") < script.index("count = stage_payload(stage)")
    assert "uninstaller_sha256" in script


def test_docs_describe_uninstaller_keeps_data_and_no_registry():
    docs = _read("docs/路径引用与迁移.md")
    assert "气象数智协作系统卸载程序.exe" in docs
    assert "气象数智协作系统清理程序.exe" in docs
    assert "首屏含安装/修复/卸载三种模式" not in docs
    assert "标准" in docs
    assert "不读写注册表" in docs
    assert "数据集" in docs
    assert "卸载程序自身" in docs
    assert "清理" in docs
    assert "更新" in docs
    assert "/VERYSILENT /CLEANDATA=0 /KEEPDESKTOP=1" in docs
    assert "检测到 … 正在运行" in docs
    assert "补建" in docs
