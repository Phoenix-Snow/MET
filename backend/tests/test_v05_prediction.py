"""v0.5 预测模块最小回归测试：请求解析、方案契约、云端 CLI 预留接口。

运行（项目根目录）：
    .venv\\Scripts\\python.exe -m pytest backend/tests/test_v05_prediction.py -q
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from backend.app.prediction import remote
from backend.app.prediction import service


def test_parse_request_daily_and_hourly():
    p = service.parse_request("预测武汉未来3天气温", {})
    assert p["freq"] == "day"
    assert p["steps"] == 3
    assert p["unit"] == "day"
    assert p["target_kind"] == "temperature"

    p = service.parse_request("武汉未来24小时降水", {})
    assert p["freq"] == "hour"
    assert p["steps"] == 24
    assert p["unit"] == "hour"
    assert p["target_kind"] == "precipitation"

    p = service.parse_request("未来一周武汉最高气温", {})
    assert p["freq"] == "day"
    assert p["steps"] == 7


def _freeze_now(monkeypatch, *args):
    """固定 plan 使用的当前时间，避免用例随真实日期漂移（数据历史已过期时 coverage 会失败）。"""
    import datetime as _dt

    class _FixedDateTime(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(*args)

    monkeypatch.setattr(service, "datetime", _FixedDateTime)


def test_plan_has_required_contract_and_unique_cards_warnings(monkeypatch):
    # GHCN 武汉日数据截止 2025-08-24：固定当前时间到次日上午，预测窗口恰好衔接数据末尾。
    _freeze_now(monkeypatch, 2025, 8, 25, 0, 0, 0)
    plan = service.plan_prediction("预测武汉未来3天气温", {})
    assert plan["dataset"]["id"]
    assert plan["target"]["variable"]
    assert plan["model"]["architecture"] in {"DLinear", "NLinear", "Analog"}
    assert plan["execution"]["backend"] == "local"
    assert plan["execution"]["cloud"]["configured"] is False
    assert plan["execution"]["cloud"]["enabled"] is False
    assert plan["coverage"]["ok"] is True
    # 前端会把 warnings 与 hardware.warnings 合并去重后展示；这里验证源数据不会出现重复文案。
    combined = list(plan.get("warnings") or []) + list(plan.get("hardware", {}).get("warnings") or [])
    assert len(combined) == len(set(combined))


def test_hourly_plan_covers_24_hours(monkeypatch):
    # 逐小时数据截止 2024-08-31 23:00：固定当前时间到该时刻，窗口从 2024-09-01 00:00 开始。
    # 用例验证的是本地样例数据上的规划逻辑：关闭同源在线刷新，保证历史截止点与冻结时间一致。
    _freeze_now(monkeypatch, 2024, 8, 31, 23, 0, 0)
    plan = service.plan_prediction("武汉未来24小时降水", {"online": False})
    assert plan["frequency"] == "hour"
    assert plan["target"]["kind"] == "precipitation"
    assert plan["requested"]["steps"] == 24
    assert plan["coverage"]["ok"] is True
    assert plan["coverage"]["total_steps_from_history"] >= 24


def test_stale_hourly_plan_anchors_to_history_end(monkeypatch):
    """数据集截止早于当前日期时，自动把目标窗口对齐到数据截止点之后，保证可以开始预测。"""
    # 关闭在线刷新，否则真实网络会拉到当前时刻的数据，不再经过“对齐数据截止点”分支。
    _freeze_now(monkeypatch, 2026, 12, 16, 5, 49, 0)
    plan = service.plan_prediction("武汉未来24小时降水", {"online": False})
    coverage = plan["coverage"]
    assert coverage["ok"] is True
    assert coverage["aligned_to_history"] is True
    assert plan["requested"]["window_start"] == "2024-09-01T00:00:00"
    assert plan["requested"]["target_end"] == "2024-09-01T23:00:00"
    assert coverage["total_steps_from_history"] == 24
    assert any("自动把预测窗口对齐到数据截止点之后" in w for w in plan["warnings"])


def test_cloud_interface_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("MET_PREDICTION_CLOUD_CLI", raising=False)
    ex = remote.CloudExecutor()
    assert ex.configured is False
    desc = ex.describe()
    assert desc["configured"] is False and desc["enabled"] is False
    with pytest.raises(RuntimeError, match="云端执行未启用"):
        ex.submit({"title": "test"}, "pred-test", {})


def test_cloud_executor_cli_protocol(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if any("fail" in part for part in cmd):
            return SimpleNamespace(returncode=2, stdout="", stderr="boom")
        return SimpleNamespace(returncode=0, stdout=json.dumps({"job_id": "job-123", "status": "queued"}), stderr="")

    monkeypatch.setattr(remote.subprocess, "run", fake_run)
    ex = remote.CloudExecutor(cli="cloud-worker")
    job = ex.submit({"title": "t"}, "pred-1", {"gpu": 1})
    assert job.job_id == "job-123"
    assert job.status == "queued"
    cmd, kwargs = calls[0]
    assert cmd == ["cloud-worker", "submit"]
    payload = json.loads(kwargs["input"])
    assert payload["prediction_id"] == "pred-1"
    assert payload["plan"] == {"title": "t"}

    with pytest.raises(RuntimeError, match="云端 CLI submit 失败"):
        remote.CloudExecutor(cli="cloud-worker-fail").submit({"title": "t"}, "pred-1", {})
