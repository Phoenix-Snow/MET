"""v0.6 硬件仲裁：预测模型（训练/推理）与本地 LLM 共享一块 GPU。

职责：
1. 互斥租约：预测模型训练/推理期间不允许本地 LLM 调用；训练前按需卸载本地 LLM，
   结束后若之前已加载则自动装回（避免抢显存/内存）。
2. 轮次规划 plan_rounds：结合「即时任务」与「模型卸载/装载时间成本」，
   决定当前硬件上一轮跑哪个模型、下一轮再跑哪个模型。
3. 审计：所有关键动作写入 gpu_events 表（也保留内存环形缓冲供前端查看）。
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from contextlib import contextmanager
from typing import Any, Iterator

from . import config

_URGENCY_BONUS = {"immediate": 30.0, "normal": 15.0, "background": 0.0}
_SWITCH_POINT_PER_SECOND = 0.5  # 每秒切换成本折算成多少优先级分（priority*10 为量纲）
_DEFAULT_LOAD_SECONDS = 20.0
_DEFAULT_UNLOAD_SECONDS = 3.0


def _task_norm(t: dict[str, Any], idx: int) -> dict[str, Any]:
    kind = str(t.get("kind") or t.get("model") or "llm").lower()
    if kind in ("prediction", "predict", "pred", "forecast", "train"):
        kind = "prediction"
    else:
        kind = "llm"
    urgency = str(t.get("urgency") or "normal").lower()
    if urgency not in _URGENCY_BONUS:
        urgency = "normal"
    try:
        priority = float(t.get("priority") if t.get("priority") is not None else 5.0)
    except (TypeError, ValueError):
        priority = 5.0
    priority = max(0.0, min(10.0, priority))
    try:
        est = max(0.0, float(t.get("est_seconds") or 0.0))
    except (TypeError, ValueError):
        est = 0.0
    try:
        vram = max(0.0, float(t.get("vram_mb") or 0.0))
    except (TypeError, ValueError):
        vram = 0.0
    return {
        "id": str(t.get("id") or f"task-{idx + 1}"),
        "kind": kind,
        "priority": priority,
        "urgency": urgency,
        "est_seconds": est,
        "vram_mb": vram,
        "title": str(t.get("title") or t.get("id") or f"任务{idx + 1}"),
    }


def plan_rounds(tasks: list[dict[str, Any]], state: dict[str, Any] | None = None,
                *, switch_point_per_second: float = _SWITCH_POINT_PER_SECOND) -> dict[str, Any]:
    """按优先级 + 卸载/装载时间成本规划 GPU 轮次。

    评分：value = priority*10 + urgency_bonus - 切换成本(秒)*折算系数。
    模型状态机（与 GpuArbiter.prediction_lease 的真实行为一致）：
    - 本地 LLM 未加载时跑 LLM：先装载（load_s）；
    - 本地 LLM 已加载时跑预测：先卸载（unload_s），本轮结束自动装回（load_s），两者都计入切换成本；
    - 本地 LLM 未加载时跑预测：无切换成本，结束后仍不加载；
    - 预测结束后的状态与预测前一致（原先加载则已装回）。
    """
    st = _state_snapshot(state)
    items = [_task_norm(t, i) for i, t in enumerate(tasks or [])]
    load_s = float(st.get("load_seconds_estimate") or _DEFAULT_LOAD_SECONDS)
    unload_s = float(st.get("unload_seconds_estimate") or _DEFAULT_UNLOAD_SECONDS)
    llm_loaded = bool(st.get("llm_loaded"))
    free_mb = st.get("free_vram_mb")
    llm_vram = float(st.get("llm_vram_mb") or 0.0)
    k = max(0.0, float(switch_point_per_second))
    remaining = list(items)
    rounds: list[dict[str, Any]] = []
    switch_seconds = 0.0
    while remaining:
        # 每个模型族取当前最佳任务（切换成本按当前状态计入分值）
        best_by_kind: dict[str, tuple[float, dict[str, Any]]] = {}
        for t in remaining:
            base = t["priority"] * 10.0 + _URGENCY_BONUS[t["urgency"]]
            if t["kind"] == "llm":
                switch_cost = 0.0 if llm_loaded else load_s
            else:
                switch_cost = (unload_s + load_s) if llm_loaded else 0.0
            value = base - switch_cost * k
            if t["kind"] not in best_by_kind or value > best_by_kind[t["kind"]][0]:
                best_by_kind[t["kind"]] = (value, {**t, "_value": value, "_switch": switch_cost})
        kind = max(best_by_kind, key=lambda kk: best_by_kind[kk][0])
        best = best_by_kind[kind]
        other_best = max((v[0] for kk, v in best_by_kind.items() if kk != kind), default=-1e9)
        # 选入本轮：同族且仍明显优于另一族的任务一起跑（摊销切换成本）
        batch = [t for t in remaining if t["kind"] == kind and (
            t["urgency"] == "immediate"
            or (t["priority"] * 10.0 + _URGENCY_BONUS[t["urgency"]]) >= other_best - 1e-9
            or t["id"] == best["id"])]
        batch.sort(key=lambda t: -(t["priority"] * 10.0 + _URGENCY_BONUS[t["urgency"]]))
        sw = 0.0
        reasons: list[str] = []
        max_need = max((float(t.get("vram_mb") or 0.0) for t in batch), default=0.0)
        if kind == "llm":
            if not llm_loaded:
                sw = load_s
                reasons.append(f"本地 LLM 未加载：本轮先装载（约 {load_s:.1f}s）再执行 LLM 任务")
            else:
                reasons.append("本地 LLM 已常驻：直接执行 LLM 任务，无切换成本")
            reasons.append(f"LLM 最佳任务分值 {best_by_kind['llm'][0]:.1f}，预测侧最佳 {other_best if other_best > -1e8 else '无'}")
        else:
            if llm_loaded:
                sw = unload_s + load_s
                reasons.append(
                    f"本地 LLM 已加载：先卸载（约 {unload_s:.1f}s）让出显存，预测结束自动装回（约 {load_s:.1f}s），"
                    f"切换成本合计 {sw:.1f}s（折算 {sw * k:.1f} 分）；预测最佳任务分值 {best_by_kind['prediction'][0]:.1f}，"
                    f"LLM 侧最佳 {other_best if other_best > -1e8 else '无'}")
                if free_mb is not None and max_need > 0 and float(free_mb) < max_need:
                    reasons.append(
                        f"当前空闲显存 {float(free_mb):.0f}MB 不足以容纳预测所需 {max_need:.0f}MB（LLM 占 {llm_vram:.0f}MB），必须切换")
            else:
                reasons.append("本地 LLM 未加载：预测无需卸载/装回，直接运行")
                if free_mb is not None and max_need > 0 and float(free_mb) < max_need:
                    reasons.append(f"警告：空闲显存 {float(free_mb):.0f}MB 可能不足预测所需 {max_need:.0f}MB")
        est = sw + sum(t["est_seconds"] for t in batch)
        rounds.append({
            "index": len(rounds) + 1,
            "kind": kind,
            "model": "prediction" if kind == "prediction" else "local_llm",
            "task_ids": [t["id"] for t in batch],
            "tasks": [{k2: t[k2] for k2 in ("id", "title", "kind", "priority", "urgency", "est_seconds", "vram_mb")} for t in batch],
            "switch_seconds": round(sw, 2),
            "estimated_round_seconds": round(est, 2),
            "reason": "；".join(reasons),
        })
        switch_seconds += sw
        for t in batch:
            remaining.remove(t)
        if kind == "llm":
            llm_loaded = True
        # 预测轮结束后 LLM 状态与预测前一致（原先加载则已被自动装回）
    return {
        "rounds": rounds,
        "state": st,
        "policy": "value=priority*10+urgency_bonus-switch_seconds*0.5；预测借用 GPU 期间 LLM 状态保持不变（先卸后装回）",
        "total_switch_seconds": round(switch_seconds, 2),
        "total_estimated_seconds": round(sum(r["estimated_round_seconds"] for r in rounds), 2),
    }


def _state_snapshot(state: dict[str, Any] | None = None) -> dict[str, Any]:
    if isinstance(state, dict) and state:
        return {
            "llm_loaded": bool(state.get("llm_loaded")),
            "load_seconds_estimate": float(state.get("load_seconds_estimate") or _DEFAULT_LOAD_SECONDS),
            "unload_seconds_estimate": float(state.get("unload_seconds_estimate") or _DEFAULT_UNLOAD_SECONDS),
            "free_vram_mb": state.get("free_vram_mb"),
            "total_vram_mb": state.get("total_vram_mb"),
            "llm_vram_mb": float(state.get("llm_vram_mb") or 0.0),
        }
    snap = ARBITER.snapshot()
    return {
        "llm_loaded": bool(snap.get("llm_loaded")),
        "load_seconds_estimate": float(snap.get("load_seconds_estimate") or _DEFAULT_LOAD_SECONDS),
        "unload_seconds_estimate": float(snap.get("unload_seconds_estimate") or _DEFAULT_UNLOAD_SECONDS),
        "free_vram_mb": snap.get("free_vram_mb"),
        "total_vram_mb": snap.get("total_vram_mb"),
        "llm_vram_mb": float(snap.get("llm_vram_mb") or 0.0),
    }


class GpuArbiter:
    def __init__(self) -> None:
        self._cond = threading.Condition(threading.RLock())
        self._mode: str | None = None          # None | "llm" | "prediction"
        self._llm_count = 0
        self._pred_task: str | None = None
        self._pred_since = 0.0
        self._events: deque[dict[str, Any]] = deque(maxlen=200)

    # ---------- 审计 ----------
    def _record(self, kind: str, action: str, task_id: str | None, detail: dict[str, Any] | None = None) -> None:
        item = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, "task_id": task_id,
                "action": action, "detail": detail or {}}
        with self._cond:
            self._events.appendleft(item)
        try:
            from .db import get_conn, utcnow
            with get_conn() as conn:
                conn.execute("INSERT INTO gpu_events(ts,kind,task_id,action,detail_json) VALUES(?,?,?,?,?)",
                             (utcnow(), kind, task_id, action, json.dumps(detail or {}, ensure_ascii=False)))
        except Exception:
            pass

    def events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._cond:
            return list(self._events)[: max(1, int(limit))]

    def state(self) -> dict[str, Any]:
        with self._cond:
            return {"mode": self._mode, "llm_active": self._llm_count, "prediction_task": self._pred_task,
                    "prediction_since": self._pred_since or None}

    def snapshot(self) -> dict[str, Any]:
        try:
            from . import local_llm
            st = local_llm.local_status()
        except Exception:
            st = {}
        gpu = st.get("gpu") if isinstance(st.get("gpu"), dict) else {}
        with self._cond:
            mode = self._mode
            llm_active = self._llm_count
            pred_task = self._pred_task
        return {
            "mode": mode,
            "holder": {"llm": "local_llm" if mode == "llm" else None,
                       "prediction": "prediction" if mode == "prediction" else None},
            "llm_active": llm_active,
            "prediction_task": pred_task,
            "local_llm_loaded": bool(st.get("loaded")),
            "local_llm_available": bool(st.get("available")),
            "local_llm_state": st.get("state"),
            "llm_loaded": bool(st.get("loaded")),
            "load_seconds_estimate": float(st.get("load_seconds_estimate") or _DEFAULT_LOAD_SECONDS),
            "unload_seconds_estimate": float(st.get("unload_seconds_estimate") or _DEFAULT_UNLOAD_SECONDS),
            "llm_vram_mb": float(st.get("vram_mb_estimate") or 0.0),
            "gpu_name": gpu.get("name"),
            "total_vram_mb": gpu.get("totalMb"),
            "used_vram_mb": gpu.get("usedMb"),
            "free_vram_mb": gpu.get("freeMb"),
            "gpu_util": gpu.get("util"),
            "local_detail": st.get("detail"),
            "events": self.events(20),
        }

    # ---------- 租约 ----------
    @contextmanager
    def llm_lease(self, task_id: str = "llm", timeout_s: float = 30.0) -> Iterator[None]:
        """本地 LLM 调用租约：预测模型占用期间等待，超时抛 TimeoutError（调用方转降级）。"""
        deadline = time.time() + max(0.1, float(timeout_s))
        with self._cond:
            while self._mode == "prediction":
                left = deadline - time.time()
                if left <= 0:
                    raise TimeoutError("预测模型正在占用 GPU，本地 LLM 本轮等待超时")
                self._cond.wait(timeout=min(0.5, left))
            self._mode = "llm"
            self._llm_count += 1
        try:
            yield
        finally:
            with self._cond:
                self._llm_count = max(0, self._llm_count - 1)
                if self._llm_count == 0 and self._mode == "llm":
                    self._mode = None
                    self._cond.notify_all()

    @contextmanager
    def prediction_lease(self, task_id: str = "prediction", *, priority: float = 5.0,
                         timeout_s: float = 1800.0, unload_llm: bool = False,
                         restore_llm: bool = False, need_vram_mb: float = 0.0) -> Iterator[dict[str, Any]]:
        """预测模型（训练/推理）租约：只等待本系统内的 LLM 调用租约结束，然后独占预测。

        绝不卸载/装回/启动外部本地 LLM 插件（unload_llm/restore_llm 仅为兼容旧调用保留，
        已不产生任何管理员操作）。若探测到外部本地模型正占用显存，仅写入警告与事件，
        由用户自行决定是否释放显存；本系统不抢、不折腾外部插件。
        """
        from . import local_llm
        deadline = time.time() + max(0.1, float(timeout_s))
        info: dict[str, Any] = {"unloaded_llm": False, "restored_llm": False, "llm_was_loaded": False, "warnings": []}
        with self._cond:
            while self._mode is not None:
                left = deadline - time.time()
                if left <= 0:
                    raise TimeoutError("GPU 被本地 LLM 或其它预测任务占用，等待超时")
                self._cond.wait(timeout=min(0.5, left))
            self._mode = "prediction"
            self._pred_task = task_id
            self._pred_since = time.time()
        try:
            try:
                st = local_llm.local_status()
                if st.get("loaded"):
                    info["llm_was_loaded"] = True
                    note = "检测到本地 LLM 模型已被外部插件加载；本系统不会自动卸载或重启本地 LLM 插件，如显存不足请手动释放"
                    info["warnings"].append(note)
                    self._record("gpu", "predict_llm_loaded_external", task_id,
                                 {"priority": priority, "need_vram_mb": need_vram_mb,
                                  "llm_model": st.get("model"), "free_mb": (st.get("gpu") or {}).get("freeMb")})
            except Exception as e:  # noqa: BLE001
                info["warnings"].append(f"读取本地 LLM 状态失败：{e}")
            yield info
        finally:
            with self._cond:
                if self._mode == "prediction" and self._pred_task == task_id:
                    self._mode = None
                    self._pred_task = None
                    self._pred_since = 0.0
                self._cond.notify_all()
            self._record("gpu", "predict_release", task_id,
                         {"warnings": info.get("warnings") or []})


ARBITER = GpuArbiter()


# ---------------- 供 API 调用的规划入口 ----------------
def plan(tasks: list[dict[str, Any]], state: dict[str, Any] | None = None) -> dict[str, Any]:
    return plan_rounds(tasks, state)


def scheduler_status() -> dict[str, Any]:
    snap = ARBITER.snapshot()
    return {
        "state": snap,
        "defaults": {"load_seconds": _DEFAULT_LOAD_SECONDS, "unload_seconds": _DEFAULT_UNLOAD_SECONDS,
                     "switch_point_per_second": _SWITCH_POINT_PER_SECOND},
        "events": ARBITER.events(30),
    }
