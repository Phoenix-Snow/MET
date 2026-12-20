"""报告智能体：Markdown 报告生成与渲染。"""
from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any


def _num(v: Any, digits: int = 1) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):.{digits}f}"
    except Exception:
        return str(v)


def build_markdown(
    task_id: str, question: str, resolved: dict[str, Any], analysis: dict[str, Any],
    quality: dict[str, Any], charts: list[dict[str, Any]], now: str,
) -> str:
    ds = resolved.get("dataset") or {}
    stats = analysis.get("stats") or {}
    unit = analysis.get("variable_unit") or ""
    kind = analysis.get("kind")
    lines: list[str] = []
    lines.append("# 天气过程分析报告")
    lines.append("")
    lines.append(f"> 任务编号：`{task_id}` ｜ 生成时间：{now} ｜ 本报告由多智能体协作自动生成，需人工复核后用于业务决策。")
    lines.append("")
    lines.append("## 一、摘要")
    lines.append("")
    lines.append(analysis.get("summary") or "（无摘要）")
    lines.append("")
    lines.append("## 二、数据与质量")
    lines.append("")
    lines.append("| 项 | 内容 |")
    lines.append("| --- | --- |")
    lines.append(f"| 数据集 | {ds.get('name')}（`{ds.get('id')}`） |")
    lines.append(f"| 来源 / 许可 | {ds.get('source') or '—'} / {ds.get('license') or '—'} |")
    lines.append(f"| 数据时段 | {ds.get('time_start') or '—'} 至 {ds.get('time_end') or '—'} |")
    lines.append(f"| 分析字段 | `{analysis.get('variable')}`（{unit or '无单位'}） |")
    lines.append(f"| 分析时段 | {analysis.get('start') or '—'} 至 {analysis.get('end') or '—'} |")
    if resolved.get("clipped"):
        lines.append("| 时段裁剪 | 请求时段超出数据覆盖范围，已裁剪并声明 |")
    lines.append(f"| 数据质量分 | {_num(ds.get('quality_score'))} / 100 |")
    lines.append(f"| 本次质量巡检 | 质量分 {_num(quality.get('score'))}，开放问题 {quality.get('issues', 0)} 条（高 {quality.get('high', 0)} 条） |")
    lines.append("")
    issues = quality.get("issue_list") or []
    if issues:
        lines.append("**质量巡检发现（前 8 条）**")
        lines.append("")
        lines.append("| 严重度 | 问题 | 说明 |")
        lines.append("| --- | --- | --- |")
        for it in issues[:8]:
            lines.append(f"| {it.get('severity')} | {it.get('code')} | {str(it.get('message', '')).replace('|', '/')} |")
        lines.append("")
    else:
        lines.append("质量巡检未发现开放问题。")
        lines.append("")
    lines.append("## 三、分析方法")
    lines.append("")
    lines.append(analysis.get("method") or "描述统计与过程识别。")
    lines.append("")
    lines.append("所有统计由确定性脚本完成（DuckDB 聚合 + 规则识别），不依赖生成式文本猜测数值；报告中的数字均可在证据链产物中复算。")
    lines.append("")
    lines.append("## 四、统计结果")
    lines.append("")
    lines.append("| 指标 | 数值 |")
    lines.append("| --- | --- |")
    lines.append(f"| 样本数 / 有效值 | {stats.get('n', '—')} / {stats.get('valid', '—')} |")
    lines.append(f"| 均值 | {_num(stats.get('mean'))} {unit} |")
    lines.append(f"| 最大值 | {_num(stats.get('max'))} {unit} |")
    lines.append(f"| 最小值 | {_num(stats.get('min'))} {unit} |")
    # 温度等强度量的“合计”没有物理意义，仅对降水量等可累加要素显示
    if kind != "temperature":
        lines.append(f"| 合计 | {_num(stats.get('sum'))} {unit} |")
    lines.append(f"| P50 / P90 / P95 | {_num(stats.get('p50'))} / {_num(stats.get('p90'))} / {_num(stats.get('p95'))} {unit} |")
    lines.append(f"| 标准差 | {_num(stats.get('std'))} {unit} |")
    lines.append("")
    hits = analysis.get("threshold_hits") or {}
    if kind == "precipitation" and hits:
        lines.append("**阈值命中**")
        lines.append("")
        lines.append("| 指标 | 天数/次数 |")
        lines.append("| --- | --- |")
        lines.append(f"| 降水日（≥0.1 mm） | {hits.get('rain_days_0.1', '—')} |")
        lines.append(f"| 中雨及以上（≥10 mm） | {hits.get('rain_days_10', '—')} |")
        lines.append(f"| 大雨及以上（≥25 mm） | {hits.get('rain_days_25', '—')} |")
        lines.append(f"| 暴雨及以上（≥50 mm） | {hits.get('rain_days_50', '—')} |")
        lines.append("")
        events = analysis.get("events") or []
        if events:
            lines.append("**主要降水过程（按累计降水量排序）**")
            lines.append("")
            lines.append("| 起止日期 | 天数 | 累计降水 (mm) | 日最大 (mm) | 峰值日 |")
            lines.append("| --- | --- | --- | --- | --- |")
            for ev in events[:8]:
                lines.append(f"| {ev['start']} 至 {ev['end']} | {ev['days']} | {ev['total']} | {ev['max']} | {ev['peak_date']} |")
            lines.append("")
    elif kind == "temperature" and hits:
        lines.append("**阈值命中**")
        lines.append("")
        lines.append("| 指标 | 天数 |")
        lines.append("| --- | --- |")
        lines.append(f"| 日最高气温 ≥35℃ | {hits.get('days_ge_35', '—')} |")
        lines.append(f"| 日最低气温 ≤0℃ | {hits.get('days_le_0', '—')} |")
        lines.append("")
        events = analysis.get("events") or {}
        for key, label in (("hot", "高温过程"), ("cold", "低温过程")):
            evs = events.get(key) or []
            if evs:
                lines.append(f"**主要{label}**")
                lines.append("")
                lines.append("| 起止日期 | 天数 | 峰值 | 峰值日 |")
                lines.append("| --- | --- | --- | --- |")
                for ev in evs[:6]:
                    lines.append(f"| {ev['start']} 至 {ev['end']} | {ev['days']} | {ev['max']} | {ev['peak_date']} |")
                lines.append("")
    monthly = analysis.get("monthly") or []
    lines.append("## 五、月尺度汇总")
    lines.append("")
    if monthly:
        agg_label = "月累计值" if kind == "precipitation" else "月均值"
        lines.append(f"| 月份 | {agg_label} | 日样本数 | 月内最大日值 |")
        lines.append("| --- | --- | --- | --- |")
        for m in monthly[:36]:
            lines.append(f"| {m['month']} | {_num(m['value'])} {unit} | {m['count']} | {_num(m.get('max'))} {unit} |")
        lines.append("")
    else:
        lines.append("（该数据没有时间维或无有效日序列，不做月尺度汇总）")
        lines.append("")
    lines.append("## 六、图表")
    lines.append("")
    if charts:
        for c in charts:
            aid = c.get("artifact_id") or c.get("id")
            if aid:
                lines.append(f"![{c.get('title') or c.get('name')}](/api/artifacts/{aid}/file)")
                lines.append("")
    else:
        lines.append("（本次任务未生成图表）")
        lines.append("")
    lines.append("## 七、证据链与可复现性")
    lines.append("")
    lines.append("| 产物 | 类型 | 说明 |")
    lines.append("| --- | --- | --- |")
    for c in charts:
        lines.append(f"| {c.get('name')} | 图像 | 基于标准化数据与统计产物生成 |")
    lines.append("| 分析结论 JSON | 结构化结果 | 含统计量、阈值命中、过程列表与日尺度序列 |")
    lines.append("| 数据质量巡检 JSON | 治理结果 | 由 data-steward 对源数据复算生成 |")
    lines.append("")
    lines.append("任务与产物元数据登记在任务板中，可按任务编号回查。所有数值来自公开样例或已登记数据集，本报告不修改原始数据。")
    lines.append("")
    lines.append("## 八、局限与声明")
    lines.append("")
    lines.append("- 本报告为描述性/诊断性分析，不包含未来预报或模型训练；未来预测请使用「未来预测」页面。")
    lines.append("- 降水过程、高温/低温过程的阈值是面向演示的规则，未做区域气候态校准；缺测未插补，极端值结论对数据完整性敏感。")
    lines.append("- 自动审校只验证数值复算与产物完整性，不能替代气象业务人员对物理合理性和业务影响的判断。")
    lines.append("- AI 生成内容可能出错，正式使用前须由责任人复核。")
    lines.append("")
    return "\n".join(lines) + "\n"


def append_review(path: str, review: dict[str, Any]) -> None:
    p = Path(path)
    text = p.read_text(encoding="utf-8") if p.exists() else ""
    lines = ["", "## 九、自动审校结论", ""]
    lines.append(f"- 审校状态：**{review.get('verdict', 'unknown')}**")
    lines.append(f"- 审校时间：{review.get('checked_at', '')}")
    for chk in review.get("checks") or []:
        lines.append(f"- [{ '通过' if chk.get('passed') else '未通过' }] {chk.get('name')}：{chk.get('detail', '')}")
    if review.get("notes"):
        lines.append(f"- 说明：{review['notes']}")
    lines.append("")
    p.write_text(text + "\n".join(lines), encoding="utf-8")


def _inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda m: f'<a href="{m.group(2)}" target="_blank" rel="noopener">{m.group(1)}</a>', text)
    return text


def render_markdown(md: str) -> str:
    """将报告 Markdown 渲染为自包含 HTML 片段。优先使用 markdown 库，缺失时使用内置转换。"""
    try:
        import markdown  # type: ignore

        return markdown.markdown(md, extensions=["tables", "fenced_code", "sane_lists"])
    except Exception:
        pass
    out: list[str] = []
    lines = md.splitlines()
    i = 0
    in_list = False
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            if in_list:
                out.append("</ul>")
                in_list = False
            i += 1
            continue
        if stripped.startswith("```"):
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if m:
            if in_list:
                out.append("</ul>")
                in_list = False
            lvl = len(m.group(1))
            out.append(f"<h{lvl}>{_inline(m.group(2))}</h{lvl}>")
            i += 1
            continue
        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:|-]+\|[\s:|-]*$", lines[i + 1]):
            if in_list:
                out.append("</ul>")
                in_list = False
            rows = [stripped]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i].strip())
                i += 1
            cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
            out.append("<table><thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in cells[0]) + "</tr></thead><tbody>")
            for row in cells[1:]:
                out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in row) + "</tr>")
            out.append("</tbody></table>")
            continue
        if stripped.startswith("- ") or stripped.startswith("* "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(stripped[2:])}</li>")
            i += 1
            continue
        if stripped.startswith(">"):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<blockquote>{_inline(stripped.lstrip('> '))}</blockquote>")
            i += 1
            continue
        m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if m:
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f'<figure><img src="{html.escape(m.group(2))}" alt="{html.escape(m.group(1))}"><figcaption>{html.escape(m.group(1))}</figcaption></figure>')
            i += 1
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        out.append(f"<p>{_inline(stripped)}</p>")
        i += 1
    if in_list:
        out.append("</ul>")
    return "\n".join(out)
