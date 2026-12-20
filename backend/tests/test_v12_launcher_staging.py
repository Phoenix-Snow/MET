"""v1.2 启动器：启动页快速自检、可选完整自检、限时一次性启动凭证。"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
import tempfile

import pytest

from backend import integrity, launcher


class _Clock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _wait(predicate, timeout: float = 4.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition was not met before timeout")


class _FakeIntegrity:
    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.calls = 0
        self.probes = 0
        self.fail = False
        self.lock = threading.Lock()
        self.boot_result = {
            "ok": True,
            "checked": 5,
            "problems": [],
            "source_error": None,
        }
        self.boot_calls = 0
        self.boot_repairs = 0

    def verify_boot_files(self, root):
        with self.lock:
            self.boot_calls += 1
        return dict(self.boot_result)

    def repair_installation(self, root, deep=False):
        with self.lock:
            self.calls += 1
        self.entered.set()
        assert self.release.wait(4.0)
        with self.lock:
            failed = self.fail
        if failed:
            return {"ok": False, "restored": [], "pending": [], "failed": [{"path": "x"}], "checked": 1}
        return {"ok": True, "restored": [], "pending": [], "failed": [], "checked": 3}

    def run_environment_probe(self, root):
        with self.lock:
            self.probes += 1
        return {"ok": True}


@pytest.fixture
def launcher_server(monkeypatch):
    servers = []
    logs: list[str] = []
    monkeypatch.setenv(
        "MET_LAUNCHER_CREDENTIAL_FILE",
        str(Path(tempfile.mkdtemp()) / "launcher_credential.bin"),
    )
    monkeypatch.setattr(launcher, "_log", logs.append)
    monkeypatch.setattr(launcher, "_find_python", lambda: "python-test")
    launcher.STATE["last_error"] = None

    def make(fake, certificate=None):
        monkeypatch.setattr(launcher, "_integrity", fake)
        server = launcher.LauncherHTTPServer(("127.0.0.1", 0))
        if certificate is not None:
            server.certificate = certificate
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()
        servers.append((server, thread, fake))
        return server, thread

    yield make, logs
    for server, thread, fake in servers:
        fake.release.set()
        server.shutdown()
        server.server_close()
        thread.join(2.0)


def _post(server, path: str, payload: dict) -> tuple[int, dict, float]:
    port = server.server_address[1]
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=2.0) as response:
            return response.status, json.loads(response.read().decode("utf-8")), time.perf_counter() - started
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8")), time.perf_counter() - started


def test_certificate_is_short_lived_tamper_proof_and_single_use():
    clock = _Clock()
    cert = launcher.LaunchCertificate(ttl_seconds=30, clock=clock)
    token = cert.issue()
    assert cert.status()["available"] is True
    assert cert.validate(token) is True
    assert cert.validate(token + "x") is False
    other = launcher.LaunchCertificate(ttl_seconds=30, clock=clock, secret=b"x" * 32)
    assert other.validate(token) is False
    assert cert.consume(token) is True
    assert cert.consume(token) is False
    assert cert.validate(token) is False
    assert cert.status()["token"] is None
    fresh = cert.issue()
    assert cert.validate(fresh) is True
    clock.advance(31)
    assert cert.validate(fresh) is False
    assert cert.consume(fresh) is False
    assert cert.status()["available"] is False
    cert.revoke()


def test_boot_check_runs_alone_then_heavy_home_check_is_background(launcher_server):
    make, logs = launcher_server
    fake = _FakeIntegrity()
    server, _ = make(fake)
    assert not server.page_ready.is_set()
    assert fake.calls == 0
    # 启动页阶段只做小范围检查，不执行全量 repair_installation。
    assert launcher._run_boot_check(server) is True
    assert server.page_ready.is_set()
    assert server.page_state["state"] == "ready"
    assert fake.boot_calls == 1 and fake.calls == 0
    assert any("bootcheck state=ready" in line for line in logs)
    # 主页全量检查由独立的 daemon 线程运行，不在 HTTP 线程或首屏阶段阻塞。
    fake.release.clear()
    assert server.schedule_main_check("startup") is True
    assert fake.entered.wait(2.0)
    assert server.checking is True
    assert server.repair_state["state"] == "checking"
    assert server.certificate.status()["available"] is False
    fake.release.set()
    _wait(lambda: not server.checking)
    assert server.repair_state["state"] == "ready"
    assert server.certificate.status()["available"] is True
    assert fake.calls == 1 and fake.probes == 1


def test_click_during_background_check_queues_without_blocking_then_auto_starts(launcher_server):
    make, logs = launcher_server
    fake = _FakeIntegrity()
    fake.release.clear()
    server, _ = make(fake)
    launcher._run_boot_check(server)
    assert server.schedule_main_check("startup") is True
    assert fake.entered.wait(2.0)
    status, data, elapsed = _post(server, "/api/system/start", {"selfcheck": True})
    assert status == 202 and data["queued"] is True
    assert elapsed < 0.5  # HTTP 立即返回，不等待被阻塞的自检线程
    assert server.checking is True and server.start_pending is True
    assert server.repair_state["state"] == "checking"
    assert server.action is None
    fake.release.set()
    _wait(lambda: server.action == "start")
    _wait(lambda: not server.checking)
    assert server.start_pending is False and server.starting is True
    assert server.repair_state["state"] == "ready"
    # 自动进入主页时后台完成的新凭证已在临界区被消费，不泄漏到页面。
    assert server.certificate.status()["available"] is False
    assert fake.calls == 1
    assert any("start queued while main selfcheck is still running" in line for line in logs)


def test_completed_check_can_direct_start_once_with_valid_certificate(launcher_server):
    make, _ = launcher_server
    fake = _FakeIntegrity()
    server, _ = make(fake)
    launcher._run_boot_check(server)
    assert server.schedule_main_check("startup") is True
    _wait(lambda: server.repair_state["state"] == "ready" and not server.checking)
    state = server.certificate.status()
    assert state["available"] is True and state["token"]
    status, data, _ = _post(
        server, "/api/system/start", {"certificate": state["token"], "selfcheck": True}
    )
    assert status == 200 and data["accepted"] == "certificate"
    _wait(lambda: server.action == "start")
    assert fake.calls == 1
    assert server.certificate.validate(state["token"]) is False
    assert server.certificate.consume(state["token"]) is False
    assert server.start_pending is False and server.starting is True


def test_expired_or_tampered_certificate_forces_fresh_check_and_auto_start(launcher_server):
    make, logs = launcher_server
    fake = _FakeIntegrity()
    clock = _Clock()
    server, _ = make(fake, launcher.LaunchCertificate(ttl_seconds=20, clock=clock))
    launcher._run_boot_check(server)
    server.schedule_main_check("startup")
    _wait(lambda: server.repair_state["state"] == "ready" and not server.checking)
    original = server.certificate.status()["token"]
    assert original and fake.calls == 1
    # 伪造凭证不得直接进入主页，且会重新全量自检。
    status, data, _ = _post(
        server,
        "/api/system/start",
        {"certificate": original + "tampered", "selfcheck": True},
    )
    assert status == 202 and data["queued"] is True
    _wait(lambda: server.action == "start")
    _wait(lambda: not server.checking)
    assert fake.calls == 2
    assert any("certificate_expired_or_invalid" in line for line in logs)
    assert server.certificate.status()["available"] is False


def test_expired_untouched_certificate_is_hidden_and_a_click_rechecks(launcher_server):
    make, _ = launcher_server
    fake = _FakeIntegrity()
    clock = _Clock()
    server, _ = make(fake, launcher.LaunchCertificate(ttl_seconds=10, clock=clock))
    launcher._run_boot_check(server)
    server.schedule_main_check("startup")
    _wait(lambda: server.repair_state["state"] == "ready" and not server.checking)
    assert fake.calls == 1
    clock.advance(11)
    assert server.certificate.status()["available"] is False
    assert server.certificate.status()["token"] is None
    status, data, _ = _post(server, "/api/system/start", {"selfcheck": True})
    assert status == 202 and data["queued"] is True
    _wait(lambda: server.action == "start")
    _wait(lambda: not server.checking)
    assert fake.calls == 2
    assert server.start_pending is False and server.starting is True


def test_failed_home_check_clears_pending_and_retry_repairs_then_starts(launcher_server):
    make, logs = launcher_server
    fake = _FakeIntegrity()
    fake.fail = True
    server, _ = make(fake)
    launcher._run_boot_check(server)
    server.schedule_main_check("startup")
    _wait(lambda: server.repair_state["state"] == "degraded" and not server.checking)
    assert server.starting is False and server.start_pending is False
    assert server.certificate.status()["available"] is False
    fake.fail = False
    status, data, _ = _post(server, "/api/system/start", {"selfcheck": True})
    assert status == 202 and data["queued"] is True
    _wait(lambda: server.action == "start")
    _wait(lambda: not server.checking)
    assert fake.calls == 2
    assert server.repair_state["state"] == "ready"
    assert any("retry_after_check_failure" in line for line in logs)


@pytest.mark.parametrize("payload", [{}, {"selfcheck": False}])
def test_unchecked_selfcheck_starts_immediately_without_full_repair(launcher_server, payload):
    make, logs = launcher_server
    fake = _FakeIntegrity()
    server, _ = make(fake)
    launcher._run_boot_check(server)
    assert fake.boot_calls == 1 and fake.calls == 0
    status, data, elapsed = _post(server, "/api/system/start", payload)
    assert status == 200 and data["accepted"] == "skipped"
    assert elapsed < 0.5
    _wait(lambda: server.action == "start")
    assert server.start_pending is False and server.starting is True
    # 未勾选自检：不执行全量 repair_installation，也不做环境探测。
    assert fake.calls == 0 and fake.probes == 0
    assert server.certificate.status()["available"] is False
    assert any("mode=skip" in line for line in logs)


def test_degraded_full_check_still_requires_repair_before_start(launcher_server):
    make, logs = launcher_server
    fake = _FakeIntegrity()
    fake.fail = True
    server, _ = make(fake)
    launcher._run_boot_check(server)
    server.schedule_main_check("startup")
    _wait(lambda: server.repair_state["state"] == "degraded" and not server.checking)
    fake.fail = False
    # 上次完整自检失败（degraded）时，即使未勾选自检也先强制修复再启动。
    status, data, _ = _post(server, "/api/system/start", {"selfcheck": False})
    assert status == 202 and data["queued"] is True
    _wait(lambda: server.action == "start")
    _wait(lambda: not server.checking)
    assert fake.calls == 2
    assert server.repair_state["state"] == "ready"
    assert server.start_pending is False and server.starting is True
    assert any("retry_after_check_failure" in line for line in logs)


def test_boot_degraded_page_forces_selfcheck_even_when_unchecked(launcher_server):
    make, logs = launcher_server
    fake = _FakeIntegrity()
    fake.boot_result = {
        "ok": False,
        "checked": 5,
        "problems": [{"path": "backend/frontend/launcher.html", "kind": "hash_mismatch"}],
        "source_error": None,
    }
    server, _ = make(fake)
    assert launcher._run_boot_check(server) is False
    assert server.page_state["state"] == "degraded"
    status, data, _ = _post(server, "/api/system/start", {"selfcheck": False})
    assert status == 202 and data["queued"] is True
    _wait(lambda: server.action == "start")
    _wait(lambda: not server.checking)
    assert fake.calls == 2  # boot 阶段修复 1 次 + 启动前完整自检 1 次
    assert fake.probes == 1
    assert server.repair_state["state"] == "ready"
    assert server.start_pending is False and server.starting is True


def test_boot_check_repairs_only_when_bootstrap_assets_fail(launcher_server):
    make, logs = launcher_server
    fake = _FakeIntegrity()
    fake.boot_result = {
        "ok": False,
        "checked": 4,
        "problems": [{"path": "backend/frontend/launcher.html", "kind": "missing"}],
        "source_error": None,
    }
    original_repair = fake.repair_installation

    def repair(root, deep=False):
        fake.boot_result = {"ok": True, "checked": 5, "problems": [], "source_error": None}
        fake.boot_repairs += 1
        return original_repair(root, deep=deep)

    fake.repair_installation = repair
    server, _ = make(fake)
    assert launcher._run_boot_check(server) is True
    assert server.page_ready.is_set()
    assert fake.boot_calls == 2 and fake.boot_repairs == 1
    assert server.page_state["state"] == "ready"
    assert any("needs repair" in line for line in logs)


def test_boot_verify_reads_only_bootstrap_assets_and_full_repair_restores_them(tmp_path):
    root = tmp_path / "met"
    for relative in (*integrity.BOOTSTRAP_FILES, "backend/launcher.py", "README.md"):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("test " + relative, encoding="utf-8")
    runtime = root / "runtime"
    runtime.mkdir()
    (runtime / "meta.sqlite").write_bytes(b"user-data")
    integrity.build_backup(root, version="1.0.0", build_id="test")
    assert integrity.verify_boot_files(root)["ok"] is True
    (root / "backend/frontend/launcher.html").unlink()
    broken = integrity.verify_boot_files(root)
    assert broken["ok"] is False
    assert broken["problems"] == [{"path": "backend/frontend/launcher.html", "kind": "missing", "critical": True}]
    repaired = integrity.repair_installation(root)
    assert repaired["ok"] is True
    assert integrity.verify_boot_files(root)["ok"] is True
    assert (runtime / "meta.sqlite").read_bytes() == b"user-data"
