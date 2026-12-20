"""多智能体协作工作流：指挥 → 数据管家 → 气象分析 → 图表 → 报告 → 审校。"""
from __future__ import annotations

import json
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

from . import kb, local_llm, privacy
from .agents.core import Blackboard
from .analysis import pick_dataset, run_analysis
from .charts import make_charts
from .config import REPORT_DIR
from .db import get_conn, record_event, row_to_dict, update_task, utcnow
from .governance import get_dataset, list_issues, run_governance
from .query import aggregate_stats
from .reports import append_review, build_markdown
from .paths import encode_path


def _load_task(task_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    return row_to_dict(row) if row else None


def _close_open_agents(task_id: str, status: str = "error") -> None:
    now = utcnow()
    with get_conn() as conn:
        conn.execute("UPDATE agents SET status=?, finished_at=? WHERE task_id=? AND status='running'", (status, now, task_id))


def run_task(task_id: str) -> None:
    task = _load_task(task_id)
    if not task:
        return
    bb = Blackboard(task_id)
    params = task.get("request") or {}
    question = task.get("question") or ""
    try:
        update_task(task_id, status="running", stage="orchestrating", progress=3, error=None)
        bb.event("task_started", "任务进入多智能体协作流程")
        orchestrator = bb.start_agent("orchestrator", "指挥调度智能体")
        try:
            sim_tasks = kb.similar_tasks(question, top_k=3, allow_llm=False, exclude_id=task_id)
        except Exception:  # noqa: BLE001
            sim_tasks = {"hits": []}
        plan = {
            "question": question,
            "params": params,
            "pipeline": [
                {"role": "data-steward", "task": "选择数据、复算质量并登记问题"},
                {"role": "met-analyst", "task": "描述统计与天气过程识别"},
                {"role": "chart-artist", "task": "生成过程图与月尺度图"},
                {"role": "report-writer", "task": "汇总证据链生成报告"},
                {"role": "reviewer", "task": "独立复算数值并审校产物完整性"},
            ],
            "contract": "只做描述性/诊断性分析；共享任务板与产物目录；未来预测由独立的预测流程处理；涉及私有数据访问时由隐私守卫智能体（本地模型）裁决放行/遮盖/拒绝。",
        }
        bb.add_step(orchestrator, "解析请求并生成计划", seq=1, inp={"question": question, "params": params},
                    output={"pipeline": [x["role"] for x in plan["pipeline"]], "mode": "weather_process_analysis",
                            "similar_tasks": sim_tasks.get("hits") or []})
        bb.set_stage("data-steward", 12)

        # 1. 数据管家
        steward = bb.start_agent("data-steward", "数据管家智能体")
        resolved = pick_dataset(question, params)
        ds_id = resolved["dataset"]["id"]
        variable = resolved["variable"]
        gov = run_governance(ds_id)
        issues = list_issues(ds_id)
        per = next((x for x in gov.get("per_dataset", []) if x.get("dataset_id") == ds_id), {})
        ds_rec = get_dataset(ds_id) or resolved["dataset"]
        resolved["dataset"] = ds_rec
        # v0.6 隐私守卫：私有数据集的跨智能体产物改用统一标识/公开标签（本机计算照常进行）
        priv_info = privacy.resource_info("dataset", ds_id) or {}
        priv_dec = privacy.guard("data-steward", "dataset", ds_id, action="local_compute",
                                 purpose=question, use_llm=False)
        priv_masked = bool(priv_dec.get("masked"))
        ds_display = privacy.anonymized_name(priv_info) if priv_masked else (ds_rec.get("name") or "")
        quality = {
            "dataset_id": ds_id, "name": ds_rec.get("name"), "score": per.get("score"),
            "issues": per.get("issues", len(issues)), "high": per.get("high", 0),
            "issue_counts": ds_rec.get("issue_counts", {}), "issue_list": issues,
            "governance_run_id": gov.get("run_id"),
        }
        q_art_id, _ = bb.save_json(steward, "数据质量巡检与数据选择结论", "quality.json",
                                   {"resolved": {"dataset": {k: ds_rec.get(k) for k in ("id", "name", "source", "license", "adapter", "time_start", "time_end")},
                                                 "variable": variable, "kind": resolved.get("kind"), "start": resolved.get("start"), "end": resolved.get("end"),
                                                 "clipped": resolved.get("clipped")},
                                    "quality": quality, "governance": gov}, meta={"agent": "data-steward"})
        bb.add_step(steward, f"选择数据 `{ds_id}` 与字段 `{variable}`，执行质量巡检", seq=1,
                    inp={"question": question, "params": params},
                    output={"dataset_id": ds_id, "dataset_name": ds_rec.get("name"), "variable": variable,
                            "start": resolved.get("start"), "end": resolved.get("end"),
                            "quality_score": per.get("score"), "issues": len(issues), "high": per.get("high", 0)},
                    evidence=[q_art_id])
        bb.finish_agent(steward, f"选定 {ds_rec.get('name')} / {variable}；质量分 {per.get('score')}；开放问题 {len(issues)} 条")
        bb.event("handoff", "数据管家向气象分析智能体交接数据与质量结论", {"artifact_id": q_art_id})
        bb.set_stage("met-analyst", 35)

        # 2. 气象分析
        analyst = bb.start_agent("met-analyst", "气象分析智能体")
        analysis = run_analysis(resolved, question)
        analysis["dataset_quality"] = ds_rec.get("quality_score")
        a_art_id, _ = bb.save_json(analyst, "分析结论（统计/阈值/过程/日序列）", "analysis.json",
                                   analysis, meta={"agent": "met-analyst", "variable": variable})
        bb.add_step(analyst, "执行描述统计、阈值命中统计与过程识别", seq=1,
                    inp={"dataset_id": ds_id, "variable": variable, "start": resolved.get("start"), "end": resolved.get("end")},
                    output={"summary": analysis.get("summary"), "threshold_hits": analysis.get("threshold_hits"),
                            "events": analysis.get("events") if not isinstance(analysis.get("events"), list) else len(analysis.get("events") or []),
                            "daily_points": len(analysis.get("daily_points") or []), "months": len(analysis.get("monthly") or [])},
                    evidence=[q_art_id, a_art_id])
        bb.finish_agent(analyst, analysis.get("summary", "")[:180])
        bb.event("handoff", "气象分析智能体向图表与报告智能体交接分析结论", {"artifact_id": a_art_id})
        bb.set_stage("chart-artist", 58)

        # 3. 图表
        chart_agent = bb.start_agent("chart-artist", "图表智能体")
        chart_dir = bb.dir
        raw_charts = make_charts(task_id, analysis, chart_dir)
        charts: list[dict[str, Any]] = []
        for c in raw_charts:
            art_id = bb.register_file(chart_agent, "image", c["name"], c["path"],
                                      meta={"title": c.get("title"), "description": c.get("description")})
            c = {**c, "artifact_id": art_id}
            charts.append(c)
        bb.add_step(chart_agent, "生成逐日变化图与月尺度汇总图", seq=1,
                    inp={"points": len(analysis.get("daily_points") or []), "months": len(analysis.get("monthly") or [])},
                    output={"charts": [{"id": c["artifact_id"], "name": c["name"]} for c in charts]},
                    evidence=[c["artifact_id"] for c in charts] + [a_art_id])
        bb.finish_agent(chart_agent, f"生成 {len(charts)} 张图表")
        bb.set_stage("report-writer", 78)

        # 4. 报告
        writer = bb.start_agent("report-writer", "报告智能体")
        now_local = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if priv_masked:
            resolved_report = {**resolved, "dataset": {**resolved["dataset"], "name": ds_display,
                                                       "source": "已隐私遮盖", "source_url": "", "path": ""}}
        else:
            resolved_report = resolved
        md = build_markdown(task_id, question, resolved_report, analysis, quality, charts, now_local)
        if priv_masked:
            md = privacy.mask_text(md, priv_info)
        # v0.7 报告摘要：公开数据集云端优先/本地兜底；私有数据集仅本地/抽取式
        is_public = str(ds_rec.get("sensitivity") or "").lower() == "public"
        try:
            report_summary = kb.summarize_text(md, kind="analysis_report", allow_llm=True,
                                               sensitive=not is_public)
        except Exception:  # noqa: BLE001
            report_summary = {"summary": "", "backend": "none", "fallback": "摘要生成异常"}
        if report_summary.get("summary"):
            _label = {"local": "本地模型", "cloud": "云端模型"}.get(str(report_summary.get("backend")), "抽取式回退")
            md += ("\n\n## 附：报告摘要（" + _label + "）\n\n" + report_summary["summary"] + "\n")
        report_path = REPORT_DIR / f"{task_id}.md"
        report_path.write_text(md, encoding="utf-8")
        report_title = (question or f"{ds_display} 分析报告")
        report_id = bb.add_report(report_title, report_path,
                                  meta={"task_id": task_id, "dataset_id": ds_id, "variable": variable,
                                        "privacy_masked": priv_masked, "privacy_decision": priv_dec.get("decision"),
                                        "summary": report_summary.get("summary"),
                                        "summary_backend": report_summary.get("backend")})
        bb.add_step(writer, "整合数据质量、统计结论与图表，生成 Markdown 报告", seq=1,
                    inp={"analysis_artifact": a_art_id, "charts": len(charts)},
                    output={"report_id": report_id, "report_path": encode_path(report_path), "sections": 8},
                    evidence=[q_art_id, a_art_id] + [c["artifact_id"] for c in charts])
        bb.finish_agent(writer, f"报告已生成：{report_path.name}（需人工复核）")
        bb.event("handoff", "报告智能体提交报告与证据链给审校智能体", {"report_id": report_id})
        bb.set_stage("reviewer", 92)

        # 5. 独立审校（从黑板读取产物并复算）
        reviewer = bb.start_agent("reviewer", "审校智能体")
        stored = json.loads(Path(bb.dir / "analysis.json").read_text(encoding="utf-8"))
        fresh = aggregate_stats(ds_id, variable, resolved.get("start"), resolved.get("end"))
        checks: list[dict[str, Any]] = []

        def _eq(a: Any, b: Any, tol: float = 1e-6) -> bool:
            try:
                if a is None and b is None:
                    return True
                return abs(float(a) - float(b)) <= max(tol, 1e-9 * max(1.0, abs(float(a)), abs(float(b))))
            except Exception:
                return a == b

        stored_stats = stored.get("stats") or {}
        fresh_stats = dict(fresh)
        # 分析产物把开尔文换算成摄氏度后写入 analysis.json；审校复算需按同一口径比较。
        if stored_stats.get("unit") == "℃" and stored_stats.get("unit_original"):
            for k in ("mean", "max", "min", "p50", "p90", "p95", "sum"):
                if fresh_stats.get(k) is not None:
                    fresh_stats[k] = float(fresh_stats[k]) - 273.15
        stat_ok = all(_eq(stored_stats.get(k), fresh_stats.get(k)) for k in ("n", "valid", "mean", "max", "min", "sum", "p95"))
        checks.append({"name": "数值复算一致性", "passed": bool(stat_ok),
                       "detail": "重新对标准化数据执行 DuckDB 聚合并与 analysis.json 对比（n/valid/mean/max/min/sum/p95）"})
        charts_ok = all(Path(c["path"]).exists() for c in charts) and len(charts) >= 1
        checks.append({"name": "图表产物完整性", "passed": bool(charts_ok), "detail": f"检查 {len(charts)} 个 PNG 文件存在且非空"})
        report_text = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
        report_ok = ("## 一、摘要" in report_text and "## 八、局限与声明" in report_text and len(report_text) > 500)
        checks.append({"name": "报告结构与证据链", "passed": bool(report_ok), "detail": "检查摘要、方法、结果、图表、证据链、局限声明等章节存在"})
        quality_ok = (ds_rec.get("quality_score") is not None) and bool(ds_rec.get("variables"))
        checks.append({"name": "数据质量与元数据", "passed": bool(quality_ok),
                       "detail": f"质量分 {ds_rec.get('quality_score')}；目录字段 {len(ds_rec.get('variables') or [])} 个"})
        verdict = "通过（数值复算一致，产物齐全；仍需人工复核业务含义）" if all(c["passed"] for c in checks) else "需人工复核（存在未通过检查项）"
        review = {"verdict": verdict, "passed": all(c["passed"] for c in checks), "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                  "checks": checks, "notes": "审校智能体从任务黑板读取 analysis.json 与报告，重新查询源数据复算关键统计量；未通过项已保留供人工处理。"}
        r_art_id, _ = bb.save_json(reviewer, "独立审校结论", "review.json", review, meta={"agent": "reviewer"})
        append_review(str(report_path), review)
        # v0.7 报告归档进知识库：可见性继承数据集分类（仅显式 public 数据集才公开，其余私有）
        kb_doc_id = None
        try:
            final_md = report_path.read_text(encoding="utf-8")
            kb_doc = kb.archive_report(report_title, final_md, dataset_id=ds_id,
                                       tags=[variable] if variable else [], source="report")
            kb_doc_id = kb_doc.get("id")
        except Exception:  # noqa: BLE001
            kb_doc_id = None
        with get_conn() as conn:
            row = conn.execute("SELECT meta_json FROM reports WHERE id=?", (report_id,)).fetchone()
            meta = json.loads(row["meta_json"]) if row and row["meta_json"] else {}
            meta.update({"review_verdict": verdict, "review_passed": review["passed"], "kb_doc_id": kb_doc_id})
            conn.execute("UPDATE reports SET meta_json=? WHERE id=?", (json.dumps(meta, ensure_ascii=False), report_id))
        report_art_id = bb.register_file(reviewer, "report", "分析报告（Markdown）", report_path,
                                         meta={"title": question or "天气过程分析报告", "review_verdict": verdict})
        bb.add_step(reviewer, "独立复算关键统计量并审校图表/报告完整性", seq=1,
                    inp={"analysis_artifact": a_art_id, "report_id": report_id},
                    output={"verdict": verdict, "checks": checks},
                    evidence=[a_art_id, report_art_id, r_art_id])
        bb.finish_agent(reviewer, verdict)
        bb.set_stage("completed", 100)

        # 6. 汇总裁决
        bb.add_step(orchestrator, "汇总共享成果并关闭任务", seq=2,
                    inp={"artifacts": len(bb.artifacts()), "review": verdict},
                    output={"summary": analysis.get("summary"), "report_id": report_id, "verdict": verdict},
                    evidence=[q_art_id, a_art_id, report_art_id, r_art_id])
        bb.finish_agent(orchestrator, f"任务完成：{len(charts)} 张图、1 份报告，审校结论：{verdict}")
        result = {
            "summary": analysis.get("summary"),
            "dataset_id": ds_id, "dataset_name": ds_display, "variable": variable,
            "kind": resolved.get("kind"), "start": resolved.get("start"), "end": resolved.get("end"),
            "quality_score": ds_rec.get("quality_score"), "quality_issues": len(issues),
            "stats": analysis.get("stats"), "threshold_hits": analysis.get("threshold_hits"),
            "events": analysis.get("events"), "monthly": analysis.get("monthly"),
            "report_id": report_id, "report_path": encode_path(report_path),
            "privacy": {"decision": priv_dec.get("decision"), "masked": priv_masked,
                        "policy": priv_dec.get("policy"), "audit_id": priv_dec.get("audit_id")},
            "report_summary": report_summary.get("summary"),
            "report_summary_backend": report_summary.get("backend"),
            "kb_doc_id": kb_doc_id,
            "artifact_ids": [a["id"] for a in bb.artifacts()],
            "review": {"verdict": verdict, "passed": review["passed"], "checks": checks},
        }
        update_task(task_id, status="completed", stage="completed", progress=100, result_json=result, finished_at=utcnow())
        bb.event("task_completed", "任务完成", {"report_id": report_id, "verdict": verdict})
    except Exception as e:  # noqa: BLE001
        msg = f"{type(e).__name__}: {e}"
        _close_open_agents(task_id, "error")
        update_task(task_id, status="failed", stage="failed", error=msg, finished_at=utcnow())
        record_event(task_id, "task_failed", msg, {"trace": traceback.format_exc()[-2000:]})
        raise
