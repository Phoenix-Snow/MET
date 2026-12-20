"""v2.0 启动器：同一进程内 TTL 有效期内回到启动页复用上次自检结果。

完整自检为可选项：首次会话中模拟用户勾选「启动前运行完整自检」并点击启动。
"""
from __future__ import annotations

import time
from pathlib import Path
import tempfile

from backend import launcher


class _FakeIntegrity:
    def __init__(self) -> None:
        self.calls = 0
        self.probes = 0
        self.boot_calls = 0

    def verify_boot_files(self, root):
        self.boot_calls += 1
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


def _harness(monkeypatch, ttl: str = "300"):
    monkeypatch.setenv("MET_LAUNCH_CERT_TTL_SECONDS", ttl)
    monkeypatch.setenv(
        "MET_LAUNCHER_CREDENTIAL_FILE",
        str(Path(tempfile.mkdtemp()) / "launcher_credential.bin"),
    )
    logs: list[str] = []
    monkeypatch.setattr(launcher, "_log", logs.append)
    monkeypatch.setattr(launcher, "_find_python", lambda: "python-test")
    monkeypatch.setattr(launcher, "_acquire_single_instance", lambda: True)
    monkeypatch.setattr(launcher, "_open_ui", lambda: None)
    fake = _FakeIntegrity()
    monkeypatch.setattr(launcher, "_integrity", fake)
    main_calls = {"count": 0, "error": None}
    servers: list = []

    def fake_main_session():
        main_calls["count"] += 1
        delay = main_calls.get("delay", 0.0)
        if delay:
            time.sleep(delay)
        return main_calls["error"]

    monkeypatch.setattr(launcher, "_run_main_session", fake_main_session)

    def bind(retry_seconds: float):
        server = launcher.LauncherHTTPServer(("127.0.0.1", 0))
        servers.append(server)
        index = len(servers)

        def scripted_serve(poll_interval: float = 0.2) -> None:
            if index == 1:
                # 用户勾选自检并点击启动：调度完整自检，完成后自动启动。
                assert server.schedule_main_check("requested") is True
                _wait(lambda: server.repair_state.get("state") == "ready" and not server.checking)
                server.action = "start"
            elif index == 2:
                main_calls["second_initial_state"] = server.repair_state.get("state")
                main_calls["second_initial_checking"] = bool(server.checking)
                status_before = server.certificate.status()
                main_calls["second_initial_cert_available"] = bool(
                    status_before.get("available") and status_before.get("token")
                )
                if main_calls.get("delay", 0.0) == 0.0 and not main_calls.get("error"):
                    status = server.certificate.status()
                    main_calls["second_cert_available"] = bool(status.get("available") and status.get("token"))
                    main_calls["second_repair_state"] = server.repair_state.get("state")
                    # 若缓存命中，这里应已有 ready 状态与凭证，不需要等待自检线程。
                    main_calls["second_checking"] = bool(server.checking)
                else:
                    # 未勾选自检/自检过期：不会自动重跑完整自检；模拟用户再次勾选后点击。
                    assert server.repair_state.get("state") == "idle" and not server.checking
                    main_calls["second_opt_in_ran"] = True
                    assert server.schedule_main_check("requested") is True
                    _wait(
                        lambda: server.repair_state.get("state") == "ready"
                        and not server.checking
                        and server.full_check_at is not None
                    )
                time.sleep(0.05)
                server.action = "exit"
            else:  # pragma: no cover - 本测试最多两个启动页会话
                server.action = "exit"

        server.serve_forever = scripted_serve  # type: ignore[method-assign]
        return server

    monkeypatch.setattr(launcher, "_bind_launcher", bind)
    return fake, main_calls, logs, servers


def test_full_check_records_reuse_metadata(monkeypatch, tmp_path):
    monkeypatch.setenv("MET_LAUNCH_CERT_TTL_SECONDS", "300")
    monkeypatch.setenv(
        "MET_LAUNCHER_CREDENTIAL_FILE", str(tmp_path / "launcher_credential.bin")
    )
    monkeypatch.setattr(launcher, "_log", lambda *a, **k: None)
    monkeypatch.setattr(launcher, "_find_python", lambda: "python-test")
    monkeypatch.setattr(launcher, "_integrity", _FakeIntegrity())
    server = launcher.LauncherHTTPServer(("127.0.0.1", 0))
    try:
        assert launcher._run_boot_check(server) is True
        launcher._run_selfcheck(server, "startup")
        assert server.full_check_at is not None
        assert server.full_check_report is not None
        assert server.full_check_report["state"] == "ready"
        assert server.repair_state["state"] == "ready"
        assert server.certificate.status()["available"] is True
    finally:
        server.server_close()


def test_returning_to_launcher_within_ttl_reuses_check_and_reissues_certificate(monkeypatch):
    fake, main_calls, logs, servers = _harness(monkeypatch, ttl="300")
    assert launcher.run(["--no-browser", "--wait-port"]) == 0
    # 首次会话完整自检一次；主服务退出后 TTL 内回到启动页不再重跑全量自检。
    assert fake.calls == 1 and fake.probes == 1
    assert main_calls["count"] == 1
    assert main_calls["second_cert_available"] is True
    assert main_calls["second_repair_state"] == "ready"
    assert main_calls["second_checking"] is False
    assert any("selfcheck cache hit" in line for line in logs)
    second = servers[1]
    assert second.repair_state["state"] == "ready"
    assert second.certificate.status()["available"] is True
    assert len(servers) == 2


def test_returning_to_launcher_after_ttl_waits_for_opt_in_check(monkeypatch):
    fake, main_calls, logs, servers = _harness(monkeypatch, ttl="0.3")
    main_calls["delay"] = 0.4  # 主服务运行超过凭证 TTL
    assert launcher.run(["--no-browser", "--wait-port"]) == 0
    assert main_calls["count"] == 1
    # 回到启动页时不自动重跑完整自检，等待用户勾选后才执行。
    assert main_calls["second_initial_state"] == "idle"
    assert main_calls["second_initial_checking"] is False
    assert main_calls["second_initial_cert_available"] is False
    assert main_calls["second_opt_in_ran"] is True
    assert fake.calls == 2 and fake.probes == 2
    assert not any("selfcheck cache hit" in line for line in logs)
    assert servers[1].full_check_at is not None


def test_failed_main_start_clears_cached_check(monkeypatch):
    fake, main_calls, logs, servers = _harness(monkeypatch, ttl="300")
    monkeypatch.setattr(launcher, "_set_last_error", lambda *a, **k: None)
    main_calls["error"] = "主服务启动失败（模拟）"
    assert launcher.run(["--no-browser", "--wait-port"]) == 0
    # 上次启动失败不得复用 TTL：第二次回到启动页不自动重跑，直到用户再次勾选自检。
    assert main_calls["second_initial_state"] == "idle"
    assert main_calls["second_initial_checking"] is False
    assert main_calls["second_initial_cert_available"] is False
    assert main_calls["second_opt_in_ran"] is True
    assert fake.calls == 2 and fake.probes == 2
    assert not any("selfcheck cache hit" in line for line in logs)
    assert servers[1].full_check_at is not None
