"""轻量多智能体内核：任务板、智能体登记、共享黑板（产物/步骤/事件）。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ..config import ARTIFACT_DIR, ensure_runtime_dirs
from ..db import get_conn, new_id, record_event, row_to_dict, update_task, utcnow
from ..paths import encode_path


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class Blackboard:
    """一个任务共享的协作黑板：所有智能体读写同一任务目录与数据库登记。"""

    def __init__(self, task_id: str):
        self.task_id = task_id
        self.dir = ARTIFACT_DIR / task_id
        ensure_runtime_dirs()
        self.dir.mkdir(parents=True, exist_ok=True)

    def event(self, etype: str, message: str, data: dict | None = None) -> None:
        record_event(self.task_id, etype, message, data)

    def set_stage(self, stage: str, progress: float) -> None:
        update_task(self.task_id, stage=stage, progress=float(progress))

    def start_agent(self, role: str, name: str) -> str:
        aid = new_id("agent")
        now = utcnow()
        with get_conn() as conn:
            conn.execute("INSERT INTO agents(id,task_id,role,name,status,started_at) VALUES(?,?,?,?,?,?)",
                         (aid, self.task_id, role, name, "running", now))
        self.event("agent_started", f"{name} 开始工作", {"agent_id": aid, "role": role})
        return aid

    def finish_agent(self, agent_id: str, summary: str = "", status: str = "done") -> None:
        now = utcnow()
        with get_conn() as conn:
            conn.execute("UPDATE agents SET status=?, summary=?, finished_at=? WHERE id=?",
                         (status, summary, now, agent_id))
        self.event("agent_finished", f"智能体 {agent_id} {status}", {"agent_id": agent_id, "summary": summary})

    def add_step(self, agent_id: str | None, name: str, *, seq: int = 1, inp: dict | None = None,
                 output: dict | None = None, evidence: list[str] | None = None, status: str = "done") -> int:
        now = utcnow()
        with get_conn() as conn:
            cur = conn.execute(
                """INSERT INTO steps(task_id,agent_id,seq,name,status,input_json,output_json,evidence_json,started_at,finished_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (self.task_id, agent_id, seq, name, status,
                 json.dumps(inp or {}, ensure_ascii=False, default=str),
                 json.dumps(output or {}, ensure_ascii=False, default=str),
                 json.dumps(evidence or [], ensure_ascii=False), now, now),
            )
            return int(cur.lastrowid)

    def register_file(self, agent_id: str | None, type_: str, name: str, path: str | Path,
                      meta: dict | None = None, artifact_id: str | None = None) -> str:
        p = Path(path)
        aid = artifact_id or new_id("art")
        now = utcnow()
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO artifacts(id,task_id,agent_id,type,name,path,sha256,meta_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (aid, self.task_id, agent_id, type_, name, encode_path(p), sha256_file(p),
                 json.dumps(meta or {}, ensure_ascii=False, default=str), now),
            )
        self.event("artifact_created", f"产物已登记：{name}", {"artifact_id": aid, "type": type_})
        return aid

    def save_json(self, agent_id: str | None, name: str, filename: str, data: Any,
                  meta: dict | None = None) -> tuple[str, Path]:
        p = self.dir / filename
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        aid = self.register_file(agent_id, "json", name, p, meta=meta)
        return aid, p

    def add_report(self, title: str, path: str | Path, meta: dict | None = None) -> str:
        rid = new_id("rep")
        now = utcnow()
        with get_conn() as conn:
            conn.execute("INSERT INTO reports(id,task_id,title,path,meta_json,created_at) VALUES(?,?,?,?,?,?)",
                         (rid, self.task_id, title, encode_path(path), json.dumps(meta or {}, ensure_ascii=False), now))
        self.event("report_created", f"报告已生成：{title}", {"report_id": rid})
        return rid

    def artifacts(self) -> list[dict[str, Any]]:
        with get_conn() as conn:
            rows = conn.execute("SELECT * FROM artifacts WHERE task_id=? ORDER BY created_at, id", (self.task_id,)).fetchall()
        return [row_to_dict(r) or {} for r in rows]
