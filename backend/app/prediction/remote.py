"""云端训练/推理预留接口（v0.5 只留接口，不在系统内实际调度云端）。

设计目标：未来可以把同一份 PredictionPlan 通过外部 CLI 提交到云端服务器，
再由云端返回任务状态与结果文件；本版本只提供协议和命令行适配器，
不接入 Web UI，也不会把本地任务自动转发到云端。

激活方式（未来部署时）：
    set MET_PREDICTION_CLOUD_CLI=ssh user@host "python -m cloud_worker"

外部 CLI 约定（stdin 传 JSON，stdout 返回 JSON）：
    <cli> describe
    <cli> submit      # stdin: {"plan": {...}, "prediction_id": "...", "params": {...}}
    <cli> status      # stdin: {"job_id": "..."}
    <cli> fetch       # stdin: {"job_id": "..."}
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class CloudJob:
    """云端任务句柄（与本地 prediction 任务可通过 prediction_id 关联）。"""
    provider: str
    job_id: str
    status: str
    prediction_id: str = ""
    endpoint: str = ""
    meta: dict[str, Any] | None = None


class CloudExecutor:
    """通过外部 CLI 操作云端服务器的预留适配器。

    未设置 MET_PREDICTION_CLOUD_CLI 时 describe() 返回 configured=False，
    任何 submit/status/fetch 调用都会抛出明确错误，绝不会伪造云端结果。
    """

    def __init__(self, cli: str | None = None):
        self.cli = (cli or os.environ.get("MET_PREDICTION_CLOUD_CLI") or "").strip()

    @property
    def configured(self) -> bool:
        return bool(self.cli)

    def describe(self) -> dict[str, Any]:
        return {
            "provider": "external-cli",
            "configured": self.configured,
            "cli": self.cli or None,
            "env": "MET_PREDICTION_CLOUD_CLI",
            "enabled": False,
            "commands": ["describe", "submit", "status", "fetch"],
            "note": "仅保留云端训练/推理接口，本地执行优先；未来配置外部 CLI 后可提交同一份预测方案。",
        }

    def _run(self, action: str, payload: dict[str, Any] | None = None, timeout: int = 120) -> dict[str, Any]:
        if not self.configured:
            raise RuntimeError(
                "云端执行未启用：请先设置环境变量 MET_PREDICTION_CLOUD_CLI（只保留接口，不会自动使用云端）。"
            )
        cmd = [*shlex.split(self.cli, posix=os.name != "nt"), action]
        proc = subprocess.run(
            cmd,
            input=json.dumps(payload or {}, ensure_ascii=False),
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"云端 CLI {action} 失败（exit {proc.returncode}）：{(proc.stderr or proc.stdout)[:400]}")
        raw = (proc.stdout or "").strip()
        if not raw:
            raise RuntimeError(f"云端 CLI {action} 未返回 JSON")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"云端 CLI {action} 返回的不是 JSON：{raw[:200]}") from e
        if not isinstance(data, dict):
            raise RuntimeError(f"云端 CLI {action} 返回格式应为 JSON 对象")
        return data

    def submit(self, plan: dict[str, Any], prediction_id: str = "", params: dict[str, Any] | None = None) -> CloudJob:
        data = self._run("submit", {"plan": plan, "prediction_id": prediction_id, "params": params or {}})
        return CloudJob(
            provider="external-cli",
            job_id=str(data.get("job_id") or ""),
            status=str(data.get("status") or "submitted"),
            prediction_id=prediction_id,
            endpoint=str(data.get("endpoint") or ""),
            meta=data,
        )

    def status(self, job_id: str) -> dict[str, Any]:
        return self._run("status", {"job_id": job_id})

    def fetch(self, job_id: str) -> dict[str, Any]:
        return self._run("fetch", {"job_id": job_id})


def cloud_interface() -> dict[str, Any]:
    """供 API / 方案展示的云端接口描述（不触发任何云端调用）。"""
    return CloudExecutor().describe()


def _cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v0.5 预测云端执行预留接口（默认禁用）")
    parser.add_argument("action", choices=["describe", "submit", "status", "fetch"])
    parser.add_argument("--plan-file", help="submit 时读取的 PredictionPlan JSON 文件；缺省从 stdin 读取")
    parser.add_argument("--prediction-id", default="", help="关联的本地 prediction_id")
    args = parser.parse_args(argv)
    ex = CloudExecutor()
    if args.action == "describe":
        print(json.dumps(ex.describe(), ensure_ascii=False, indent=2))
        return 0
    try:
        if args.action == "submit":
            raw = open(args.plan_file, encoding="utf-8").read() if args.plan_file else sys.stdin.read()
            payload = json.loads(raw)
            plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else payload
            job = ex.submit(plan, prediction_id=args.prediction_id or str(payload.get("prediction_id") or ""), params=payload.get("params"))
            print(json.dumps(asdict(job), ensure_ascii=False, indent=2))
        elif args.action == "status":
            payload = json.loads(sys.stdin.read() or "{}")
            print(json.dumps(ex.status(str(payload.get("job_id") or "")), ensure_ascii=False, indent=2))
        elif args.action == "fetch":
            payload = json.loads(sys.stdin.read() or "{}")
            print(json.dumps(ex.fetch(str(payload.get("job_id") or "")), ensure_ascii=False, indent=2))
        return 0
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": str(e)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
