"""v2.2 窗口关闭即全退：主服务 + 启动器 + 不拉起新的启动器。"""
from __future__ import annotations

import time

from backend import desktop, launcher
from backend.app import api


class _FakeIntegrity:
    def __init__(self) -> None:
        self.calls = 0
        self.probes = 0

    def verify_boot_files(self, root):
        return {"ok": True, "checked": 5, "problems": [], "source_error": None}

    def repair_installation(self, root, deep=False):
        self.calls += 1
        return {"ok": True, "restored": [], "pending": [], "failed": [], "checked": 3}

    def run_environment_probe(self, root):
        self.probes += 1
        return {"ok": True}


def _wait(predicate, timeout: float = 4.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition was not met before timeout")


def test_window_close_flag_fresh_consumed_stale_ignored(monkeypatch, tmp_path):
    flag = tmp_path / "window_close.flag"
    monkeypatch.setattr(launcher, "WINDOW_CLOSE_FLAG", flag)
    assert launcher._window_close_requested() is False

    flag.write_text(str(time.time()), encoding="utf-8")
    assert launcher._window_close_requested() is True
    assert not flag.exists()

    flag.write_text(str(time.time() - 60), encoding="utf-8")
    assert launcher._window_close_requested() is False
    assert not flag.exists()


def test_launcher_exits_after_main_session_when_window_closed(monkeypatch, tmp_path):
    flag = tmp_path / "window_close.flag"
    monkeypatch.setattr(launcher, "WINDOW_CLOSE_FLAG", flag)
    monkeypatch.setenv("MET_LAUNCH_CERT_TTL_SECONDS", "300")
    monkeypatch.setenv(
        "MET_LAUNCHER_CREDENTIAL_FILE", str(tmp_path / "launcher_credential.bin")
    )
    logs: list[str] = []
    monkeypatch.setattr(launcher, "_log", logs.append)
    monkeypatch.setattr(launcher, "_find_python", lambda: "python-test")
    monkeypatch.setattr(launcher, "_acquire_single_instance", lambda: True)
    monkeypatch.setattr(launcher, "_open_ui", lambda: None)
    monkeypatch.setattr(launcher, "_integrity", _FakeIntegrity())
    binds = {"count": 0}

    def fake_main_session():
        flag.write_text(str(time.time()), encoding="utf-8")
        return None

    monkeypatch.setattr(launcher, "_run_main_session", fake_main_session)

    def bind(retry_seconds: float):
        binds["count"] += 1
        server = launcher.LauncherHTTPServer(("127.0.0.1", 0))

        def scripted_serve(poll_interval: float = 0.2) -> None:
            # 完整自检为可选项：不勾选时启动页不会再自动调度完整自检。
            assert server.repair_state.get("state") == "idle" and not server.checking
            server.action = "start"

        server.serve_forever = scripted_serve  # type: ignore[method-assign]
        return server

    monkeypatch.setattr(launcher, "_bind_launcher", bind)

    assert launcher.run(["--no-browser", "--wait-port"]) == 0
    # 窗口关闭标记生效：主服务退出后不再重新接管端口进入启动页。
    assert binds["count"] == 1
    assert not flag.exists()
    assert any("window closed: exiting launcher with main service" in line for line in logs)


def test_desktop_window_close_stops_main_and_marks_launcher(monkeypatch, tmp_path):
    flag = tmp_path / "window_close.flag"
    monkeypatch.setattr(desktop, "WINDOW_CLOSE_FLAG", flag)
    monkeypatch.setattr(desktop, "RUNTIME_DIR", tmp_path)
    calls: list[tuple[str, str, dict]] = []

    def fake_local_api(path, method="GET", headers=None, timeout=1.5):
        calls.append((path, method, dict(headers or {})))
        if path == "api/launcher-status":
            return 404, None  # 主服务模式
        if path == "api/system/shutdown":
            return 200, {"ok": True}
        return None, None

    monkeypatch.setattr(desktop, "_local_api", fake_local_api)
    desktop._request_full_shutdown()

    assert calls[0][0] == "api/launcher-status"
    assert any(
        path == "api/system/shutdown"
        and method == "POST"
        and (headers.get("X-Exit-Confirm") or headers.get("x-exit-confirm")) == "1"
        for path, method, headers in calls
    )
    assert flag.exists()
    assert abs(time.time() - float(flag.read_text(encoding="utf-8").strip())) < 5


def test_desktop_window_close_exits_launcher_page(monkeypatch, tmp_path):
    flag = tmp_path / "window_close.flag"
    monkeypatch.setattr(desktop, "WINDOW_CLOSE_FLAG", flag)
    monkeypatch.setattr(desktop, "RUNTIME_DIR", tmp_path)
    calls: list[tuple[str, str]] = []

    def fake_local_api(path, method="GET", headers=None, timeout=1.5):
        calls.append((path, method))
        if path == "api/launcher-status":
            return 200, {"ok": True, "mode": "launcher", "starting": False, "start_pending": False}
        if path == "api/launcher/exit":
            return 200, {"ok": True, "exiting": True}
        return None, None

    monkeypatch.setattr(desktop, "_local_api", fake_local_api)
    desktop._request_full_shutdown()

    assert ("api/launcher/exit", "POST") in calls
    assert not flag.exists()


def test_main_shutdown_skips_launcher_successor_after_window_close(monkeypatch, tmp_path):
    monkeypatch.setattr(api.config, "RUNTIME_DIR", tmp_path)
    monkeypatch.delenv("MET_LAUNCHER_SUPERVISED", raising=False)
    flag = tmp_path / "window_close.flag"
    popen_calls: list[tuple] = []
    monkeypatch.setattr(
        api.subprocess, "Popen", lambda *a, **k: popen_calls.append(a) or object()
    )

    flag.write_text(str(time.time()), encoding="utf-8")
    api._spawn_launcher_successor()
    assert popen_calls == []

    flag.write_text(str(time.time() - 60), encoding="utf-8")
    api._spawn_launcher_successor()
    assert len(popen_calls) == 1
