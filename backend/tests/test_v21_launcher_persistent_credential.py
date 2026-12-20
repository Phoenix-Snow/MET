"""v2.1 启动器：启动凭证加密持久化（跨进程 TTL 内跳过主页自检并倒计时）。"""
from __future__ import annotations

import time
from pathlib import Path

from backend import launcher


class _FakeIntegrity:
    def __init__(self, build_id: str = "build-test") -> None:
        self.calls = 0
        self.probes = 0
        self.boot_calls = 0
        self.build_id = build_id

    def verify_boot_files(self, root):
        self.boot_calls += 1
        return {"ok": True, "checked": 5, "problems": [], "source_error": None}

    def repair_installation(self, root, deep=False):
        self.calls += 1
        return {
            "ok": True,
            "restored": [],
            "pending": [],
            "failed": [],
            "checked": 3,
            "build_id": self.build_id,
        }

    def run_environment_probe(self, root):
        self.probes += 1
        return {"ok": True}

    def load_manifest(self, root):
        return {"build_id": self.build_id}


def _setup(monkeypatch, tmp_path, fake, ttl: str = "300"):
    monkeypatch.setenv("MET_LAUNCH_CERT_TTL_SECONDS", ttl)
    monkeypatch.setenv(
        "MET_LAUNCHER_CREDENTIAL_FILE", str(tmp_path / "launcher_credential.bin")
    )
    logs: list[str] = []
    monkeypatch.setattr(launcher, "_log", logs.append)
    monkeypatch.setattr(launcher, "_find_python", lambda: "python-test")
    monkeypatch.setattr(launcher, "_acquire_single_instance", lambda: True)
    monkeypatch.setattr(launcher, "_open_ui", lambda: None)
    monkeypatch.setattr(launcher, "_set_last_error", lambda *a, **k: None)
    monkeypatch.setattr(launcher, "_integrity", fake)
    return logs


def test_persisted_credential_is_encrypted_and_tamper_detected(monkeypatch, tmp_path):
    fake = _FakeIntegrity()
    _setup(monkeypatch, tmp_path, fake)
    now = time.time()
    assert launcher._save_persisted_credential(now, now + 300, 300) is True
    path = launcher._credential_path()
    raw = path.read_bytes()
    assert raw.startswith(launcher.PERSISTED_CREDENTIAL_MAGIC)
    assert b"build-test" not in raw
    assert b"expires_at" not in raw
    assert str(int(now + 300)).encode("ascii") not in raw

    loaded = launcher._load_persisted_credential(300, now=now + 1)
    assert loaded is not None
    assert abs(loaded["expires_at"] - (now + 300)) < 1.0
    assert 298 < loaded["remaining"] < 300

    # 任意改动密文字节：解密/完整性校验失败，凭证作废。
    tampered = bytearray(raw)
    tampered[-1] ^= 0x01
    path.write_bytes(bytes(tampered))
    assert launcher._load_persisted_credential(300, now=now + 1) is None

    # 伪造明文凭证文件同样不被接受。
    path.write_bytes(b'{"v":1,"issued_at":0,"expires_at":9999999999}')
    assert launcher._load_persisted_credential(300, now=now + 1) is None


def test_certificate_can_be_issued_with_persisted_deadline():
    cert = launcher.LaunchCertificate(300, clock=lambda: 1000.0)
    token = cert.issue(expires_at=1240.0)
    status = cert.status()
    assert token
    assert status["available"] is True
    assert status["expires_at"] == 1240.0
    assert cert.consume(token) is True


def test_build_change_invalidates_persisted_credential(monkeypatch, tmp_path):
    fake = _FakeIntegrity("build-a")
    _setup(monkeypatch, tmp_path, fake)
    now = time.time()
    assert launcher._save_persisted_credential(now, now + 300, 300) is True
    assert launcher._load_persisted_credential(300, now=now + 1) is not None
    fake.build_id = "build-b"
    assert launcher._load_persisted_credential(300, now=now + 1) is None


def test_fresh_launcher_entry_skips_main_selfcheck_with_persisted_credential(monkeypatch, tmp_path):
    fake = _FakeIntegrity()
    logs = _setup(monkeypatch, tmp_path, fake)
    now = time.time()
    assert launcher._save_persisted_credential(now, now + 300, 300) is True

    observed: dict = {}
    servers: list = []

    def bind(retry_seconds: float):
        server = launcher.LauncherHTTPServer(("127.0.0.1", 0))
        servers.append(server)

        def serve(poll_interval: float = 0.2) -> None:
            observed["repair_state"] = dict(server.repair_state)
            observed["checking"] = bool(server.checking)
            observed["cert"] = server.certificate.status()
            server.action = "exit"

        server.serve_forever = serve  # type: ignore[method-assign]
        return server

    monkeypatch.setattr(launcher, "_bind_launcher", bind)
    assert launcher.run(["--no-browser", "--wait-port"]) == 0
    assert fake.calls == 0 and fake.probes == 0
    assert len(servers) == 1
    assert observed["repair_state"]["state"] == "ready"
    assert observed["checking"] is False
    assert observed["cert"]["available"] is True
    assert observed["cert"]["expires_at"] <= now + 300.01
    assert any(
        "selfcheck cache hit" in line and "source=persistent" in line
        for line in logs
    )


def test_expired_persisted_credential_waits_for_opt_in_check_and_saves_new_deadline(monkeypatch, tmp_path):
    fake = _FakeIntegrity()
    logs = _setup(monkeypatch, tmp_path, fake)
    now = time.time()
    assert launcher._save_persisted_credential(now - 400, now - 100, 300) is True

    observed: dict = {}

    def bind(retry_seconds: float):
        server = launcher.LauncherHTTPServer(("127.0.0.1", 0))

        def serve(poll_interval: float = 0.2) -> None:
            # 凭证过期：进入启动页不自动跑完整自检，等待用户勾选后才执行。
            observed["initial_state"] = server.repair_state.get("state")
            observed["initial_checking"] = bool(server.checking)
            observed["initial_cert"] = server.certificate.status()
            assert server.schedule_main_check("requested") is True
            deadline = time.time() + 4.0
            while time.time() < deadline:
                if server.repair_state.get("state") == "ready" and not server.checking:
                    break
                time.sleep(0.01)
            observed["cert"] = server.certificate.status()
            observed["repair_state"] = dict(server.repair_state)
            server.action = "exit"

        server.serve_forever = serve  # type: ignore[method-assign]
        return server

    monkeypatch.setattr(launcher, "_bind_launcher", bind)
    assert launcher.run(["--no-browser", "--wait-port"]) == 0
    assert observed["initial_state"] == "idle"
    assert observed["initial_checking"] is False
    assert observed["initial_cert"]["available"] is False
    assert fake.calls == 1 and fake.probes == 1
    assert observed["repair_state"]["state"] == "ready"
    assert observed["cert"]["available"] is True
    assert observed["cert"]["expires_at"] > now + 250
    assert not any("selfcheck cache hit" in line for line in logs)

    refreshed = launcher._load_persisted_credential(300)
    assert refreshed is not None
    assert refreshed["remaining"] > 250
    assert any("credential_saved=True" in line for line in logs)


def test_tampered_persisted_credential_is_ignored_and_opt_in_check_runs(monkeypatch, tmp_path):
    fake = _FakeIntegrity()
    _setup(monkeypatch, tmp_path, fake)
    now = time.time()
    assert launcher._save_persisted_credential(now, now + 300, 300) is True
    path = launcher._credential_path()
    raw = bytearray(path.read_bytes())
    raw[-1] ^= 0x01
    path.write_bytes(bytes(raw))

    observed: dict = {}

    def bind(retry_seconds: float):
        server = launcher.LauncherHTTPServer(("127.0.0.1", 0))

        def serve(poll_interval: float = 0.2) -> None:
            observed["initial_state"] = server.repair_state.get("state")
            observed["initial_cert"] = server.certificate.status()
            assert server.schedule_main_check("requested") is True
            deadline = time.time() + 4.0
            while time.time() < deadline:
                if server.repair_state.get("state") == "ready" and not server.checking:
                    break
                time.sleep(0.01)
            observed["repair_state"] = dict(server.repair_state)
            server.action = "exit"

        server.serve_forever = serve  # type: ignore[method-assign]
        return server

    monkeypatch.setattr(launcher, "_bind_launcher", bind)
    assert launcher.run(["--no-browser", "--wait-port"]) == 0
    assert observed["initial_state"] == "idle"
    assert observed["initial_cert"]["available"] is False
    assert fake.calls == 1 and fake.probes == 1
    assert observed["repair_state"]["state"] == "ready"


def test_launcher_page_renders_live_ttl_countdown():
    html = (Path(launcher.__file__).resolve().parent / "frontend" / "launcher.html").read_text(
        encoding="utf-8"
    )
    assert "cert.expires_at - Date.now() / 1000" in html
    assert "倒计时中" in html
    assert "setInterval(tick, 500)" in html
