"""v0.5 本地预测服务：请求解析 → 数据/模型选择 → 训练/复用 → 预测纠错 → 报告与审校。"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .. import config, kb, query as query_mod
from ..catalog import list_datasets
from ..db import get_conn, init_db, new_id, record_event, row_to_dict, utcnow
from ..paths import to_storage_refs
from . import catalog_store
from . import data as data_mod
from . import engine
from .hardware import assess_hardware
from .. import gpu_arbiter
from .remote import cloud_interface

PREDICTION_DIR = config.RUNTIME_DIR / "predictions"
MODELS_DIR = PREDICTION_DIR / "models"
PREDICTION_REPORT_DIR = config.REPORT_DIR
PREDICTION_ARTIFACT_DIR = config.ARTIFACT_DIR

MAX_ROLLOUT_CYCLES = 8
UPGRADE_THRESHOLD = 0.10
MAX_DAILY_DAYS = 30
MAX_HOURLY_STEPS = 168
PRED_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="met-predict")

_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _ensure_dirs() -> None:
    for d in (PREDICTION_DIR, MODELS_DIR, PREDICTION_REPORT_DIR, PREDICTION_ARTIFACT_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _cn_int(s: str) -> int | None:
    s = (s or "").strip()
    if s.isdigit():
        return int(s)
    if s in _CN_NUM:
        return _CN_NUM[s]
    if "十" in s:
        left, _, right = s.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return tens * 10 + ones
    return None


def _matches(text: str, unit_pattern: str) -> list[int]:
    out: list[int] = []
    for m in re.finditer(rf"(\d+|[一二两三四五六七八九十]+)\s*个?\s*{unit_pattern}", text):
        n = _cn_int(m.group(1))
        if n:
            out.append(n)
    return out


def parse_request(question: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """解析自然语言中的预测范围/频率，可被显式 params 覆盖。"""
    params = dict(params or {})
    q = question or ""
    warnings: list[str] = []
    explicit_hour = bool(re.search(r"逐小时|每小时|小时级|按小时|逐时|未来\s*(\d+|[一二两三四五六七八九十]+|几)\s*个?小时|未来几小时", q))
    explicit_day = bool(re.search(r"逐日|每天|日级|按天|未来\s*(\d+|[一二两三四五六七八九十]+|几)\s*(天|日|周)|未来几天|未来几日|未来一周", q))
    p_freq = str(params.get("freq") or params.get("frequency") or "").lower()
    if p_freq in ("hour", "hourly", "小时", "逐时"):
        freq_pref = "hour"
    elif p_freq in ("day", "daily", "日", "天"):
        freq_pref = "day"
    elif explicit_hour:
        freq_pref = "hour"
    elif explicit_day:
        freq_pref = "day"
    else:
        freq_pref = "day"

    offset_days = params.get("offset_days")
    if offset_days is None:
        if "后天" in q:
            offset_days = 2
        elif re.search(r"明天|明日", q):
            offset_days = 1
        else:
            offset_days = 0
    offset_days = int(offset_days or 0)

    hours_nums = _matches(q, r"小时")
    days_nums = _matches(q, r"(?:天|日)")
    weeks_nums = _matches(q, r"(?:周|星期)")
    few_days = bool(re.search(r"未来\s*几\s*(天|日)|未来几天|未来几日|几天", q))
    few_hours = bool(re.search(r"未来\s*几\s*小时|未来几小时", q))
    one_day = bool(re.search(r"一天|1\s*天|整日", q))

    unit_in = str(params.get("unit") or "").lower()
    steps_in = params.get("steps")
    days_in = params.get("days")
    if unit_in in ("hour", "hourly", "小时"):
        unit_in = "hour"
    elif unit_in in ("day", "daily", "日", "天"):
        unit_in = "day"
    else:
        unit_in = ""

    unit = unit_in or ("hour" if freq_pref == "hour" else "day")
    if days_in is not None:
        steps = int(days_in) * (24 if unit == "hour" else 1)
    elif steps_in is not None:
        steps = int(steps_in)
    elif unit == "hour":
        if hours_nums:
            steps = hours_nums[0]
        elif days_nums:
            steps = days_nums[0] * 24
        elif weeks_nums:
            steps = weeks_nums[0] * 7 * 24
        elif one_day:
            steps = 24
        elif few_hours:
            steps = 24
        elif re.search(r"明天|明日|后天|今天|今晚", q):
            steps = 24
        else:
            steps = 24
    else:
        if days_nums:
            steps = days_nums[0]
        elif weeks_nums:
            steps = weeks_nums[0] * 7
        elif few_days:
            steps = 3
        elif re.search(r"明天|明日|后天|今天|今日|今晚", q):
            steps = 1
        else:
            steps = 3
    steps = max(1, int(steps))
    cap = MAX_HOURLY_STEPS if unit == "hour" else MAX_DAILY_DAYS
    if steps > cap:
        warnings.append(f"预测范围 {steps}{'小时' if unit == 'hour' else '天'} 超过当前上限，已截取前 {cap}{'小时' if unit == 'hour' else '天'}。")
        steps = cap

    if unit == "hour":
        display = f"未来{steps}小时"
        if re.search(r"明天|明日", q):
            display = "明天（逐小时）"
        elif "后天" in q:
            display = "后天（逐小时）"
        elif explicit_hour and days_nums:
            display = f"未来{days_nums[0]}天逐小时"
    else:
        if re.search(r"明天|明日", q) and steps == 1:
            display = "明天"
        elif "后天" in q and steps == 1:
            display = "后天"
        elif re.search(r"今天|今日", q) and steps == 1:
            display = "今天"
        else:
            display = f"未来{steps}天"
    target_kind = None
    if re.search(r"降雨|降水|下雨|雨量|落雨|雨天|降雪|暴雪", q):
        target_kind = "precipitation"
    elif re.search(r"湿度", q):
        target_kind = "humidity"
    elif re.search(r"气压", q):
        target_kind = "pressure"
    elif re.search(r"气温|温度|冷|热|多少度|℃|°", q):
        target_kind = "temperature"
    return {
        "question": q, "freq": freq_pref, "unit": unit, "steps": steps, "offset_days": offset_days,
        "display": display, "target_kind": target_kind, "warnings": warnings,
        "explicit_hour": explicit_hour, "explicit_day": explicit_day,
    }


def _dataset_freq_hint(ds: dict[str, Any]) -> str | None:
    adapter = str(ds.get("adapter") or "")
    name = str(ds.get("name") or "")
    if adapter in ("open_meteo_json", "open_meteo_csv") or "逐小时" in name or "小时" in name:
        return "hour"
    if adapter == "ghcn_csv" or "日观测" in name or "日尺度" in name:
        return "day"
    return None


def _target_kind_hint(question: str) -> str | None:
    q = question or ""
    if re.search(r"降雨|降水|下雨|雨量|落雨|雨天|降雪|暴雪", q):
        return "precipitation"
    if re.search(r"湿度", q):
        return "humidity"
    if re.search(r"气压", q):
        return "pressure"
    if re.search(r"气温|温度|冷|热|天气|多少度|℃|°", q):
        return "temperature"
    return None


def choose_dataset(question: str, req_freq: str, params: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """按地点、时间频率、变量覆盖和数据时效对已保存数据集打分。"""
    warnings: list[str] = []
    items = [d for d in list_datasets() if d.get("status") == "ready"]
    if params.get("dataset_id"):
        for d in items:
            if d.get("id") == params["dataset_id"]:
                if not d.get("time_column"):
                    raise ValueError("选择的数据集没有时间列，无法预测")
                return d, warnings
        raise ValueError(f"数据集不存在或未就绪: {params['dataset_id']}")
    q_city = data_mod.detect_city(question)
    q_kind = _target_kind_hint(question) or "general"
    scored: list[tuple[float, dict[str, Any]]] = []
    for d in items:
        if not d.get("time_column"):
            continue
        score = 0.0
        hint = _dataset_freq_hint(d)
        if hint == req_freq:
            score += 30
        elif hint is not None:
            score -= 25
        if q_city:
            if q_city in (str(d.get("name") or "") + str(d.get("description") or "")):
                score += 60
            else:
                score -= 15
        kinds = set()
        for v in d.get("variables") or []:
            vk = data_mod.infer_kind(str(v.get("name") or ""), v)
            if vk != "other":
                kinds.add(vk)
        if q_kind == "precipitation":
            score += 20 if "precipitation" in kinds else -20
        elif q_kind == "temperature":
            score += 20 if "temperature" in kinds else -20
        elif q_kind == "humidity":
            score += 20 if "humidity" in kinds else -10
        elif q_kind == "pressure":
            score += 20 if "pressure" in kinds else -10
        else:
            if "temperature" in kinds:
                score += 8
            if "precipitation" in kinds:
                score += 8
            if "humidity" in kinds and req_freq == "hour":
                score += 3
            if "pressure" in kinds and req_freq == "hour":
                score += 3
        if d.get("adapter") == "netcdf_grid":
            score -= 70
        if (d.get("rows") or 0) > 500:
            score += 6
        elif (d.get("rows") or 0) > 100:
            score += 2
        # 数据时效加分（旧数据仍可用于训练，推理时会尝试在线最新）
        try:
            te = str(d.get("time_end") or "")
            if te:
                days_old = (datetime.now() - datetime.fromisoformat(te.replace(" ", "T")[:19])).days
                score += 12 if days_old <= 120 else (6 if days_old <= 730 else 0)
        except Exception:
            pass
        scored.append((score, d))
    if not scored:
        raise ValueError("没有可用的带时间列的数据集；请先在数据目录上传/扫描数据")
    scored.sort(key=lambda x: x[0], reverse=True)
    best_score, best = scored[0]
    hint = _dataset_freq_hint(best)
    if hint and hint != req_freq:
        warnings.append(f"请求的频率为{'逐小时' if req_freq == 'hour' else '逐日'}，但最匹配的数据集是{'逐小时' if hint == 'hour' else '逐日'}数据；将按数据集实际频率运行。")
    if q_city and q_city not in (str(best.get("name") or "") + str(best.get("description") or "")):
        warnings.append(f"未找到与“{q_city}”匹配的数据集，已选用 {best.get('name')} 作为训练数据；推理时会优先拉取该地点的最新观测。")
    return best, warnings


@dataclass
class Resolved:
    question: str
    params: dict[str, Any]
    req: dict[str, Any]
    dataset: dict[str, Any]
    load: dict[str, Any]
    names: list[str]
    target: str
    target_kind: str
    freq: str
    freq_delta: pd.Timedelta
    steps: int
    offset_days: int
    window_start: pd.Timestamp
    target_end: pd.Timestamp
    expected_history_end: pd.Timestamp
    local_effective_end: str | None
    lookback: int
    horizon: int
    kernel: int
    model_key: str
    model_dir: Path
    existing: tuple[dict[str, np.ndarray], dict[str, Any]] | None
    plan: dict[str, Any]
    mode: str = "train"
    source_key: str = ""
    source_info: dict[str, Any] = field(default_factory=dict)


def _kind_cn(kind: str) -> str:
    return {"temperature": "气温", "precipitation": "降水", "humidity": "湿度", "pressure": "气压",
            "wind": "风速"}.get(kind, "气象")


def _model_signature(source_key: str, names: list[str], freq: str, lookback: int, horizon: int) -> str:
    raw = f"{source_key}|{','.join(names)}|{freq}|L{lookback}|H{horizon}|v{engine.MODEL_VERSION}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _predict_mode(question: str, params: dict[str, Any]) -> str:
    raw = str((params or {}).get("mode") or "").strip().lower()
    if raw in ("quick", "fast", "analog", "experience", "经验", "快速"):
        return "quick"
    if raw in ("train", "model", "训练", "model_train"):
        return "train"
    if re.search(r"大模型(预测|经验|估算|估计)|快速(预测|估计|估算|模式)?|快估|不训练|免训练|不走模型|相似曲线|经验(预测|模式|判断)|凭经验", question or ""):
        return "quick"
    return "train"


def resolve_prediction(question: str, params: dict[str, Any] | None = None) -> Resolved:
    """解析请求并生成计划所需全部信息（不训练/不改库；可安全用于运行前展示）。

    训练与推理共用同一份 load_prediction_source 结果（同源刷新成功则都用刷新源，
    否则都回退同一个本地源）。预测完整序列从历史截止点之后开始，目标窗口只是其中
    截取的一段，避免图表出现 history/forecast 断裂。
    """
    params = dict(params or {})
    req = parse_request(question, params)
    warnings: list[str] = list(req.get("warnings") or [])
    ds, ds_warn = choose_dataset(question, req["freq"], params)
    warnings += ds_warn
    hint_freq = _dataset_freq_hint(ds) or req["freq"]
    sel = data_mod.pick_variables(ds, question, hint_freq)
    online_enabled = bool(params.get("online", True))
    t_fetch = time.perf_counter()
    source = data_mod.load_prediction_source(question, ds, sel["names"], hint_freq, online=online_enabled)
    fetch_seconds = round(time.perf_counter() - t_fetch, 2)
    load = source["load"]
    source_errors = list(source.get("errors") or [])
    if source_errors:
        if source.get("refreshed"):
            warnings.append("同源在线刷新有告警：" + "；".join(source_errors[:2]))
        else:
            warnings.append("同源在线刷新失败，已回退本地数据：" + "；".join(source_errors[:2]))
    actual_freq = load["freq"]
    kept = [n for n in sel["names"] if n == sel["target"] or load["valid_fraction"].get(n, 0) >= 0.25]
    if not kept:
        kept = [sel["names"][0]]
    if kept != sel["names"]:
        load = data_mod.subset_load(load, kept)
        warnings.append("已剔除缺失率过高的变量：" + "、".join(n for n in sel["names"] if n not in kept))
    names = kept
    target = sel["target"] if sel["target"] in names else names[0]
    var_meta = {n: (sel["variable_meta"].get(n) or {}) for n in names}
    target_kind = sel["target_kind"] if target == sel["target"] else data_mod.infer_kind(target, var_meta.get(target, {}))
    if load["valid_fraction"].get(target, 0) < 0.35:
        warnings.append(f"目标变量 {target} 历史缺失率较高（有效率 {load['valid_fraction'].get(target, 0) * 100:.0f}%），预测不确定度可能偏大。")

    req_steps = int(req["steps"])
    if actual_freq == "day" and req["freq"] == "hour":
        steps = max(1, math.ceil(req_steps / 24))
        unit = "day"
        warnings.append(f"没有匹配的逐小时数据，已降级为日级预测：{req_steps} 小时 → {steps} 天，无法给出逐小时降水时段。")
    elif actual_freq == "hour" and req["freq"] == "day":
        steps = req_steps * 24
        unit = "hour"
    else:
        steps = req_steps
        unit = actual_freq
    if actual_freq == "hour" and unit == "hour" and steps > MAX_HOURLY_STEPS:
        warnings.append(f"逐小时预测最多输出 {MAX_HOURLY_STEPS} 小时，已截取。")
        steps = MAX_HOURLY_STEPS
    if unit == "day" and steps > MAX_DAILY_DAYS:
        warnings.append(f"日级预测最多输出 {MAX_DAILY_DAYS} 天，已截取。")
        steps = MAX_DAILY_DAYS
    freq_delta = pd.Timedelta(hours=1) if actual_freq == "hour" else pd.Timedelta(days=1)
    now = datetime.now()
    offset_days = int(req.get("offset_days") or 0)
    today = pd.Timestamp(now.date())
    if actual_freq == "day":
        window_start = today + pd.Timedelta(days=offset_days)
    else:
        window_start = (today + pd.Timedelta(days=offset_days)) if offset_days > 0 \
            else (pd.Timestamp(now).floor("h") + pd.Timedelta(hours=1))
    target_end = window_start + freq_delta * (steps - 1)
    requested_window_start = window_start
    history_aligned = False
    history_end = pd.Timestamp(load["ts"][-1])
    history_start = pd.Timestamp(load["ts"][0])
    local_target_end = load["last_valid"].get(target) or load["time_end"]
    t_len = len(load["ts"])
    default_lookback = 96 if actual_freq == "hour" else 60
    default_horizon = 72 if actual_freq == "hour" else 14
    max_horizon = MAX_HOURLY_STEPS if actual_freq == "hour" else MAX_DAILY_DAYS
    need_steps = max(0, int(round((target_end - history_end) / freq_delta)))
    requested_need_steps = need_steps
    if need_steps > max_horizon:
        # 数据截止早于当前日期时，按数据截止点重新锚定目标窗口，
        # 与「模型训练」的历史窗口保持一致，避免过旧数据让所有预测都无法开始。
        history_aligned = True
        window_start = history_end + freq_delta * (1 + max(0, offset_days))
        target_end = window_start + freq_delta * (steps - 1)
        need_steps = max(0, int(round((target_end - history_end) / freq_delta)))
        if need_steps > max_horizon:
            window_start = history_end + freq_delta
            target_end = window_start + freq_delta * (steps - 1)
            need_steps = max(0, int(round((target_end - history_end) / freq_delta)))
        warnings.append(
            f"当前数据最新观测截止 {history_end}，按当前日期 {requested_window_start} 起的目标窗口需要前瞻 {requested_need_steps} 步，"
            f"超过单轮能力 {max_horizon} 步；已自动把预测窗口对齐到数据截止点之后（{window_start} ~ {target_end}），"
            f"本次按数据截止后的 {steps} 步预测，并在方案与报告中标注。"
        )
    horizon = min(max_horizon, max(default_horizon, need_steps))
    coverage_ok = need_steps <= max_horizon
    lead_steps = max(0, int(round((window_start - (history_end + freq_delta)) / freq_delta))) \
        if window_start > history_end else 0
    # 数据量评估：不足时先缩小 lookback；仍不足则转入大模型预测（不训练）
    lookback = default_lookback
    min_lookback = 24 if actual_freq == "hour" else 20
    training_windows = max(1, t_len - lookback - horizon + 1)
    mode = _predict_mode(question, params)
    explicit_mode = bool(str((params or {}).get("mode") or "").strip()) or bool(re.search(
        r"大模型预测|模型训练|训练模型|重新训练|强制训练|经验相似|快速|不训练|相似曲线", question or ""))
    quick_reason: str | None = None
    if t_len < lookback + horizon + 12:
        lookback = max(min_lookback, min(lookback, t_len - horizon - 12))
        training_windows = max(1, t_len - lookback - horizon + 1)
        if training_windows < 12:
            mode = "quick"
            quick_reason = f"历史数据仅 {t_len} 行，不足以稳定训练模型（至少需 lookback+horizon+12 行），改用大模型预测（不训练）。"
            lookback = max(6, min(default_lookback, max(6, t_len // 3)))
            warnings.append(quick_reason)
        else:
            warnings.append(f"历史数据偏少，已将模型窗口自适应缩小为 lookback={lookback}、horizon={horizon}。")
    kernel = (25 if actual_freq == "hour" else 7)
    if kernel > lookback:
        kernel = max(1, (lookback // 2) | 1)
    requested_arch = str(params.get("model") or "DLinear")
    requested_arch = {"dlinear": "DLinear", "nlinear": "NLinear"}.get(requested_arch.lower(), requested_arch)
    if requested_arch not in ("DLinear", "NLinear"):
        warnings.append(f"不支持的模型架构 {requested_arch}，使用 DLinear。")
        requested_arch = "DLinear"
    # 硬件评估（训练模式）与回退
    if mode == "quick":
        hardware = assess_hardware(lookback, horizon, len(names), 0, "Analog", need_training=False)
        hardware["supported"] = True
        hardware["reasons"] = []
        hardware["fallback"] = None
        hardware["fallback_reason"] = quick_reason
        hardware["warnings"] = list(hardware.get("warnings") or []) + [quick_reason or "按大模型预测模式运行（不训练模型）"]
    else:
        need_training = True
        hardware = assess_hardware(lookback, horizon, len(names), training_windows, requested_arch, need_training=need_training)
        if not hardware.get("supported"):
            if explicit_mode:
                warnings.append("本地硬件评估不支持训练，但已按你的选择保留「模型训练」；"
                                "若运行明显变慢，可改用「大模型预测」（不训练模型）。")
            else:
                quick_reason = str(hardware.get("fallback_reason") or "本地硬件评估不支持训练，自动改用大模型预测（不训练模型）。")
                warnings.append(quick_reason)
                mode = "quick"
                hardware = assess_hardware(lookback, horizon, len(names), 0, "Analog", need_training=False)
                hardware["supported"] = True
                hardware["reasons"] = []
                hardware["fallback"] = None
                hardware["fallback_reason"] = quick_reason
                hardware["warnings"] = list(hardware.get("warnings") or []) + [quick_reason]
    quick = mode == "quick"
    arch = "Analog" if quick else requested_arch
    base_key = _model_signature(source["source_key"], names, actual_freq, lookback, horizon)
    model_key = ("quick-" + base_key) if quick else base_key
    model_dir = MODELS_DIR / model_key
    existing = None if quick else (engine.load_model(model_dir) if model_dir.exists() else None)
    force_retrain = bool(params.get("force_retrain") or params.get("retrain"))
    upgrade = bool(params.get("upgrade"))
    existing_arch = str(existing[1].get("architecture", "")) if existing else ""
    arch_diff = bool(params.get("model") and requested_arch.lower() != existing_arch.lower())
    reuse_model = existing is not None and not force_retrain and not upgrade and not arch_diff
    upgrade_candidate = bool(existing is not None and not force_retrain and (upgrade or arch_diff))
    if reuse_model and existing:
        arch = str(existing[1].get("architecture") or requested_arch)
    if upgrade_candidate:
        arch = requested_arch
    if not quick and not reuse_model and not upgrade_candidate:
        arch = requested_arch
    if not coverage_ok:
        warnings.append(
            f"当前数据源最新观测截止 {history_end.date() if actual_freq == 'day' else history_end}，"
            f"单轮模型最多向前预测 {max_horizon} {'天' if actual_freq == 'day' else '小时'}，"
            f"无法覆盖目标结束 {target_end.date() if actual_freq == 'day' else target_end}；"
            "不会伪造覆盖结果，请启用/检查同源在线刷新或缩短预测范围。"
        )
    if history_end < window_start - freq_delta:
        warnings.append(
            f"数据源历史截止 {history_end} 早于目标窗口起点 {window_start}；"
            f"完整预测序列将包含从 {history_end + freq_delta} 起的衔接段（lead={lead_steps} 步）。"
        )
    if not online_enabled:
        warnings.append("已关闭同源在线刷新，训练与推理都只用本地保存的数据。")
    est_online = float(fetch_seconds or 0.0)
    est_train = 0.0 if quick else (float(hardware.get("estimated_train_seconds") or 0.0) if not reuse_model else 0.2)
    est_infer = float(hardware.get("estimated_infer_seconds") or 0.2)
    est_total = round(est_online + est_train + est_infer + (4.0 if quick else 0.6), 1)
    catalog_entry = catalog_store.selected_entry(arch if arch != "Analog" else "DLinear")
    stale = catalog_store.stale_entries(30)
    place = data_mod.detect_city(question, ds) or str(ds.get("name") or "").split(" ")[0][:12]
    label = _kind_cn(target_kind)
    title = f"{place} · {req.get('display') or ''} · {label}预测"
    if actual_freq == "hour" and req["freq"] == "day":
        title = f"{place} · {req.get('display')}逐小时 · {label}预测"
    if req["freq"] == "hour" and actual_freq == "day":
        title = f"{place} · {req.get('display')}（日级降级） · {label}预测"
    source_info = {
        "source_key": source["source_key"], "source": source.get("source"),
        "refreshed": bool(source.get("refreshed")), "online_attempted": bool(source.get("online_attempted")),
        "url": source.get("url"), "note": source.get("note"), "errors": source_errors,
        "history_start": history_start.isoformat(), "history_end": history_end.isoformat(),
        "rows": int(t_len), "fetch_seconds": fetch_seconds,
    }
    coverage_msg = (
        ("数据较旧，已按数据截止点对齐：" if history_aligned else "") +
        f"完整序列将从历史截止 {history_end} 的下一步开始，覆盖到目标结束 {target_end} 共 {need_steps} 步；"
        f"其中目标窗口从 {window_start} 开始（衔接段 {lead_steps} 步）。"
        if coverage_ok else
        f"数据源历史截止 {history_end}，单轮能力 {max_horizon} 步，目标结束 {target_end} 需要 {need_steps} 步，无法覆盖。"
    )
    plan: dict[str, Any] = {
        "version": engine.MODEL_VERSION,
        "title": title,
        "question": question,
        "mode": {
            "id": "quick" if quick else "train",
            "label": "大模型预测" if quick else "模型训练",
            "description": ("不训练模型参数：由大模型凭经验在历史同日期±90天内挑选相似曲线并加权给出预测。"
                            if quick else "Adam+L1 迭代训练、验证集早停并做 lookback×kernel 网格搜索；复用同源同格式模型。"),
            "reason": quick_reason,
        },
        "requested": {"display": req.get("display"), "steps": steps, "unit": unit,
                      "offset_days": offset_days, "window_start": window_start.isoformat(),
                      "target_end": target_end.isoformat()},
        "dataset": {"id": ds["id"], "name": ds["name"], "adapter": ds.get("adapter"),
                    "rows": ds.get("rows"), "time_start": ds.get("time_start"), "time_end": ds.get("time_end"),
                    "local_effective_end": local_target_end, "variables": names,
                    "variable_meta": var_meta, "source_key": source["source_key"]},
        "frequency": actual_freq,
        "target": {"variable": target, "kind": target_kind, "label": label,
                   "unit": (var_meta.get(target) or {}).get("unit")},
        "variables": names,
        "window": {"lookback": lookback, "horizon": horizon, "kernel": kernel,
                   "training_rows": t_len, "training_effective_end": local_target_end,
                   "history_start": history_start.isoformat(), "history_end": history_end.isoformat(),
                   "target_steps": steps, "need_steps": need_steps},
        "online": {"enabled": online_enabled, "provider": source.get("source") or "local",
                   "source_key": source["source_key"], "refreshed": bool(source.get("refreshed")),
                   "history_end": history_end.isoformat(), "url": source.get("url"),
                   "expected_history_end": history_end.isoformat(),
                   "errors": source_errors,
                   "note": source.get("note") or ""},
        "model": {"architecture": arch, "requested_architecture": requested_arch,
                  "mode": "quick" if quick else "train",
                  "reuse": bool(reuse_model), "force_retrain": force_retrain, "upgrade": upgrade,
                  "upgrade_candidate": upgrade_candidate, "model_key": model_key,
                  "model_dir": str(model_dir),
        "training_method": ("大模型预测 · LLM 同季相似曲线（不训练，不落盘）" if quick else
                                      "Adam + L1 迭代训练 + 验证集早停 + lookback×kernel 网格搜索"),
                  "existing": ({"architecture": existing[1].get("architecture"), "trained_at": existing[1].get("trained_at"),
                                "val_metrics": existing[1].get("val_metrics")} if existing else None),
                  "replacement_rule": f"同输入格式的新模型只有在验证集目标变量 MAE 比现有模型低 {int(UPGRADE_THRESHOLD * 100)}% 以上才替换，否则复用现有模型。",
                  "catalog": catalog_entry},
        "hardware": hardware,
        "coverage": {"history_end": history_end.isoformat(),
                     "history_end_expected": history_end.isoformat(),
                     "window_start": window_start.isoformat(), "target_end": target_end.isoformat(),
                     "requested_window_start": requested_window_start.isoformat(),
                     "aligned_to_history": history_aligned,
                     "direct_horizon": horizon, "max_horizon": max_horizon,
                     "lead_steps": lead_steps, "total_steps_from_history": need_steps,
                     "rollout_needed": False, "rollout_cycles": 0, "ok": coverage_ok,
                     "message": coverage_msg,
                     "note": "单轮预测从历史截止点的下一步开始；目标窗口之外的前置段作为衔接数据完整保留。滚动预测已不再用于掩盖数据缺口。"
                             + ("数据截止早于当前日期，本次目标窗口已自动对齐到数据截止点之后。" if history_aligned else "")},
        "estimated_seconds": est_total,
        "warnings": warnings,
        "catalog_stale_count": len(stale),
        "source": source_info,
        "execution": {
            "backend": "local",
            "cloud": cloud_interface(),
        },
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    return Resolved(question=question, params=params, req=req, dataset=ds, load=load, names=names,
                    target=target, target_kind=target_kind, freq=actual_freq, freq_delta=freq_delta,
                    steps=steps, offset_days=offset_days, window_start=window_start, target_end=target_end,
                    expected_history_end=history_end, local_effective_end=local_target_end,
                    lookback=lookback, horizon=horizon, kernel=kernel, model_key=model_key,
                    model_dir=model_dir, existing=existing, plan=plan, mode=("quick" if quick else "train"),
                    source_key=source["source_key"], source_info=source_info)


def plan_prediction(question: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """运行前计划：说明数据、模型、硬件、耗时和覆盖范围，不执行训练。"""
    res = resolve_prediction(question, params)
    return res.plan


# ---------------------------------------------------------------------------
# 数据库记录与步骤
# ---------------------------------------------------------------------------

_PRED_FIELDS = {"title", "status", "stage", "progress", "steps_json", "result_json",
                "error", "model_key", "report_path", "finished_at"}


def _prediction_steps() -> list[dict[str, Any]]:
    return [
        {"key": "plan", "name": "预测规划智能体", "role": "forecast-planner", "status": "pending"},
        {"key": "fetch", "name": "数据管家智能体", "role": "data-steward", "status": "pending"},
        {"key": "train", "name": "模型训练/复用", "role": "forecast-planner", "status": "pending"},
        {"key": "forecast", "name": "预测推理", "role": "forecast-planner", "status": "pending"},
        {"key": "report", "name": "图表 & 报告智能体", "role": "report-writer", "status": "pending"},
        {"key": "review", "name": "审校智能体", "role": "reviewer", "status": "pending"},
    ]


def _update_prediction(pred_id: str, **fields: Any) -> None:
    parts, vals = [], []
    for k, v in fields.items():
        if k not in _PRED_FIELDS:
            continue
        if k in {"steps_json", "result_json"} and not isinstance(v, str):
            v = json.dumps(v, ensure_ascii=False)
        parts.append(f"{k}=?")
        vals.append(v)
    if not parts:
        return
    vals.append(pred_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE predictions SET {', '.join(parts)} WHERE id=?", vals)


def get_prediction(pred_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM predictions WHERE id=?", (pred_id,)).fetchone()
    return row_to_dict(row)


def list_predictions(limit: int = 50) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM predictions ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        d = row_to_dict(row) or {}
        result = d.pop("result", None) or {}
        d["result_summary"] = {
            "headline": result.get("headline"),
            "model": "大模型预测" if ((result.get("mode") or {}).get("id") == "quick") else (result.get("model") or {}).get("architecture"),
            "freq": (result.get("window") or {}).get("freq"),
            "steps": (result.get("window") or {}).get("steps"),
            "chart_url": result.get("chart_url"),
            "report_url": result.get("report_url"),
        } if result else None
        out.append(d)
    return out


def prediction_chart_path(pred_id: str) -> Path:
    return PREDICTION_ARTIFACT_DIR / f"{pred_id}-forecast.png"


def prediction_csv_path(pred_id: str) -> Path:
    return PREDICTION_ARTIFACT_DIR / f"{pred_id}-forecast.csv"


def prediction_json_path(pred_id: str) -> Path:
    return PREDICTION_ARTIFACT_DIR / f"{pred_id}-forecast.json"


# ---------------------------------------------------------------------------
# 训练与推理
# ---------------------------------------------------------------------------

def _training_frame(res: Resolved) -> pd.DataFrame:
    df, _ = data_mod.clean_frame(res.load["ts"], res.load["values"], res.names)
    df = df[res.names]
    if res.freq == "day" and len(df) > 365 * 35:
        df = df.iloc[-365 * 35:]
    return df


def _train_one(res: Resolved, train_df: pd.DataFrame, arch: str, progress_cb=None) -> dict[str, Any]:
    series = train_df[res.names].to_numpy(dtype=float)
    if len(series) < 12:
        raise ValueError("清洗后的训练数据不足 12 行，无法训练模型")
    arch = "NLinear" if str(arch).lower() == "nlinear" else "DLinear"
    defaults = [48, 96] if res.freq == "hour" else [30, 60]
    feasible = [lb for lb in defaults if len(series) >= lb + res.horizon + 12]
    if not feasible:
        lb = max(4, min(res.lookback, len(series) - res.horizon - 12))
        feasible = [max(4, lb)]
    out = engine.fit_model(arch, series, res.names, res.freq, res.horizon,
                           lookback_candidates=feasible,
                           max_epochs=engine.DEFAULT_MAX_EPOCHS,
                           patience=engine.DEFAULT_PATIENCE,
                           lr=engine.DEFAULT_LR,
                           weight_decay=engine.DEFAULT_WEIGHT_DECAY,
                           seed=0,
                           progress_cb=progress_cb)
    out.setdefault("meta", {})["trainer"] = "adam_l1_grid_early_stop"
    return out


def _target_mae(meta: dict[str, Any] | None, target: str) -> float | None:
    vm = (meta or {}).get("val_metrics") or {}
    for item in vm.get("per_variable") or []:
        if item.get("variable") == target and item.get("mae") is not None:
            try:
                return float(item["mae"])
            except (TypeError, ValueError):
                return None
    return None


def _enrich_model_meta(out: dict[str, Any], res: Resolved, train_df: pd.DataFrame,
                       hardware: dict[str, Any]) -> dict[str, Any]:
    meta = out.setdefault("meta", {})
    cat = (res.plan.get("model") or {}).get("catalog") or {}
    meta.update({
        "prediction_version": engine.MODEL_VERSION,
        "model_key": res.model_key,
        "dataset_id": res.dataset.get("id"),
        "dataset_name": res.dataset.get("name"),
        "freq": res.freq,
        "target": res.target,
        "target_kind": res.target_kind,
        "names": list(res.names),
        "training_rows": int(len(train_df)),
        "training_start": train_df.index[0].isoformat() if len(train_df) else None,
        "training_end": train_df.index[-1].isoformat() if len(train_df) else None,
        "source_key": res.source_key,
        "data_source": res.source_info.get("source"),
        "source_refreshed": bool(res.source_info.get("refreshed")),
        "trainer": "adam_l1_grid_early_stop",
        "tuning": meta.get("tuning"),
        "hardware_supported": bool(hardware.get("supported")),
        "hardware": {"supported": hardware.get("supported"), "params_estimate": hardware.get("params_estimate"),
                     "estimated_train_seconds": hardware.get("estimated_train_seconds")},
        "paper_title": cat.get("paper_title"),
        "model_name": cat.get("model_name"),
        "paper_url": cat.get("paper_url"),
        "code_url": cat.get("code_url"),
        "input_format": cat.get("input_format"),
        "output_format": cat.get("output_format"),
        "query_time": cat.get("query_time"),
    })
    return out


def _predict_chunk(res: Resolved, state: dict[str, Any], hist_df: pd.DataFrame) -> np.ndarray:
    names = res.names
    arr = hist_df[names].to_numpy(dtype=float)
    arch = state.get("architecture")
    if arch == "Analog":
        out = engine.analog_forecast(arr, names, res.lookback, res.horizon,
                                     top_k=int(state.get("top_k") or 5))
        return out["forecast"]
    if arch == "NLinear":
        return engine.predict_nlinear(state["weights"], state["meta"], arr)
    return engine.predict_dlinear(state["weights"], state["meta"], arr)


def _season_candidates(ts: pd.DatetimeIndex, lookback: int, horizon: int,
                       anchor: pd.Timestamp, season_days: int = 90) -> list[int]:
    """与预测起点同季（±season_days 天）且不泄漏当前上下文的历史片段起点。"""
    t = len(ts)
    if t < lookback + horizon + 8:
        return []
    # 候选未来段必须结束在当前查询窗口之前：i + lookback + horizon <= t - lookback
    max_i = t - 2 * lookback - horizon
    if max_i < 0:
        max_i = t - lookback - horizon
    if max_i < 0:
        return []
    out: list[int] = []
    anchor_doy = int(anchor.dayofyear)
    for i in range(max_i + 1):
        cand = ts[i + lookback]
        doy = int(cand.dayofyear)
        diff = abs(doy - anchor_doy)
        diff = min(diff, 365 - diff)
        if diff <= season_days:
            out.append(i)
    return out


def _quick_analog_forecast(res: Resolved, history_df: pd.DataFrame,
                           warnings: list[str]) -> tuple[np.ndarray, dict[str, Any]]:
    """大模型预测（不训练模型）：同季 ±90 天内找相似窗口。

    配置了模型时由模型在候选 Top-N 中给出权重（只选候选、不编造数值）；
    未配置或调用失败时按相似度/年代衰减自动加权。
    """
    started = time.perf_counter()
    names = res.names
    arr = history_df[names].to_numpy(dtype=float)
    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    t, c = arr.shape
    L, H = res.lookback, res.horizon
    if t < L + H + 8:
        raise ValueError(f"历史数据仅 {t} 行，无法构造同季相似片段（需要至少 {L + H + 8} 行）")
    anchor = history_df.index[-1] + res.freq_delta
    idxs = _season_candidates(history_df.index, L, H, anchor, 90)
    if not idxs:
        raise ValueError(
            f"同季 ±90 天内没有可用的历史相似片段（历史 {history_df.index[0].date()} ~ "
            f"{history_df.index[-1].date()}，需要至少 {L + H} 步）。可改用模型训练模式或补充更多年份数据。")
    mean = arr.mean(axis=0)
    std = arr.std(axis=0)
    std = np.where(std > 1e-8, std, 1.0)
    z = (arr - mean) / std
    query = z[-L:]
    dists: list[float] = []
    for i in idxs:
        diff = z[i:i + L] - query
        dists.append(float(np.sqrt(np.mean(diff * diff))))
    dist_arr = np.asarray(dists, dtype=float)
    order = np.argsort(dist_arr)[: min(8, len(idxs))]
    selected = [idxs[int(k)] for k in order]
    sel_dist = [float(dist_arr[int(k)]) for k in order]
    futures = np.stack([arr[i + L:i + L + H] for i in selected], axis=0)  # (K,H,C)
    t_idx = names.index(res.target) if res.target in names else 0
    target_future = np.stack([arr[i + L:i + L + H, t_idx] for i in selected], axis=0)
    cand_info: list[dict[str, Any]] = []
    for j, i in enumerate(selected):
        fs = history_df.index[i + L]
        tf = target_future[j]
        cand_info.append({
            "index": j,
            "forecast_start": fs.isoformat(),
            "distance": round(sel_dist[j], 5),
            "similarity": round(1.0 / (1.0 + sel_dist[j]), 5),
            "target_mean": round(float(tf.mean()), 3),
            "target_min": round(float(tf.min()), 3),
            "target_max": round(float(tf.max()), 3),
            "target_first": [round(float(v), 2) for v in tf[: min(6, H)]],
        })
    weights: np.ndarray | None = None
    method = "algorithm"
    llm_model = ""
    llm_error = ""
    llm_reason = ""
    llm_backend = ""
    sensitive = str((res.dataset or {}).get("sensitivity") or "public").lower() != "public"
    try:
        from .. import local_llm
        recent = history_df[res.target].astype(float).tail(min(12, len(history_df)))
        payload = {
            "目标": f"{res.plan.get('title')}；预测起点 {anchor.isoformat()}；"
                    f"频率 {'hour' if res.freq == 'hour' else 'day'}；需预测 {H} 步",
            "目标变量": res.target,
            "当前最近观测": [round(float(v), 2) for v in recent.to_numpy()],
            "季节性约束": "只从预测起点日期前后 90 天内的历史相似片段中选择",
            "候选": cand_info,
            "要求": "从候选中挑选你认为最可靠的若干项并给出非负权重，系统会按权重平均候选的真实历史后续值；"
                    "不要编造数值。只输出 JSON：{\"weights\":[{\"index\":0,\"weight\":0.4}],\"reason\":\"不超过80字\"}",
        }
        system = ("你是气象预测的相似曲线权重评估助手。你只负责从给定的同季历史相似候选中分配权重，"
                  "不能生成或修改任何预测数值。仅输出 JSON。")
        # 路由：私有数据只用本地 LLM；公开数据本地优先、云端兜底；都不可用时走算法相似度
        llm_res = local_llm.chat(
            "prediction.analog_weights",
            [{"role": "system", "content": system},
             {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            sensitive=sensitive, allow_cloud=not sensitive, max_tokens=800, timeout=60)
        reply = str(llm_res.get("text") or "")
        llm_backend = str(llm_res.get("backend") or "")
        llm_model = f"{llm_backend}:{llm_res.get('model')}" if llm_backend else str(llm_res.get("model") or "")
        m = re.search(r"\{[\s\S]*\}", reply)
        data = json.loads(m.group(0)) if m else {}
        items = data.get("weights") if isinstance(data, dict) else None
        if isinstance(items, list):
            wmap: dict[int, float] = {}
            for it in items:
                if not isinstance(it, dict):
                    continue
                try:
                    j = int(it.get("index"))
                    w = float(it.get("weight"))
                except (TypeError, ValueError):
                    continue
                if 0 <= j < len(selected) and w > 0:
                    wmap[j] = wmap.get(j, 0.0) + w
            if wmap:
                w = np.zeros(len(selected), dtype=float)
                for j, val in wmap.items():
                    w[j] = val
                weights = w / w.sum()
                method = "llm"
                llm_reason = str(data.get("reason") or "")[:160]
            else:
                llm_error = "模型未返回有效权重"
        else:
            llm_error = "模型回复中没有 weights 数组"
    except Exception as e:  # noqa: BLE001
        llm_error = f"{type(e).__name__}: {str(e)[:160]}"
    if weights is None:
        ages = np.asarray([max(0.0, (anchor - history_df.index[i + L]).days / 365.0) for i in selected])
        w = 1.0 / (np.asarray(sel_dist, dtype=float) + 0.05) / (1.0 + 0.06 * ages)
        weights = w / w.sum()
        method = "algorithm"
        if llm_error:
            warnings.append("大模型预测的相似权重选择未生效，已用算法相似度权重：" + llm_error)
    pred = np.tensordot(weights, futures, axes=(0, 0))
    meta: dict[str, Any] = {
        "architecture": "Analog", "version": engine.MODEL_VERSION,
        "mode": "quick", "method": method,
        "method_label": ("本地模型选权重" if llm_backend == "local" else
                         ("云端模型选权重" if llm_backend == "cloud" else "模型选权重")) if method == "llm" else "算法相似度",
        "lookback": int(L), "horizon": int(H), "names": list(names),
        "n_channels": int(c), "params": 0, "top_k": int(len(selected)),
        "season_window_days": 90, "anchor": anchor.isoformat(),
        "candidates_considered": int(len(idxs)),
        "neighbors": [{"index": int(i), "forecast_start": str(history_df.index[i + L].isoformat()),
                       "weight": round(float(weights[j]), 5), "distance": round(sel_dist[j], 5)}
                      for j, i in enumerate(selected)],
        "weights": [round(float(x), 5) for x in weights],
        "llm": {"used": method == "llm", "backend": llm_backend, "model": llm_model,
                "reason": llm_reason, "error": llm_error, "sensitive": sensitive},
        "training_seconds": 0.0, "elapsed_seconds": round(time.perf_counter() - started, 3),
        "trained_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    return pred, meta


def _forecast_horizon(res: Resolved, state: dict[str, Any], history_df: pd.DataFrame,
                      warnings: list[str]) -> tuple[pd.DataFrame, pd.DataFrame, int, dict[str, Any]]:
    """单轮输出完整序列 [history_end+1步, target_end]，并截出目标窗口。

    返回 (full_df, target_df, lead_steps, quick_meta)。不再滚动外推、不再用滚动掩盖数据缺口。
    """
    delta = res.freq_delta
    history_end = pd.Timestamp(history_df.index[-1])
    need = int(round((res.target_end - history_end) / delta))
    if need <= 0:
        raise ValueError(f"历史数据截止 {history_end} 已到达/超过目标结束 {res.target_end}，无法预测未来")
    if need > res.horizon:
        raise ValueError(f"数据覆盖不足：从历史截止 {history_end} 到目标结束 {res.target_end} 需要 {need} 步，"
                         f"单轮模型 horizon={res.horizon}；不会伪造覆盖结果。")
    arch = state.get("architecture")
    if arch == "Analog":
        raw, quick_meta = _quick_analog_forecast(res, history_df, warnings)
    else:
        raw = np.asarray(_predict_chunk(res, state, history_df), dtype=float)
        quick_meta = dict((state.get("meta") or {}))
    if raw.ndim != 2 or raw.shape[0] < need or raw.shape[1] != len(res.names):
        raise RuntimeError(f"预测模型返回了不合法的结果形状（{raw.shape}，需要至少 {need} 步 × {len(res.names)} 变量）")
    fc_ts = pd.date_range(history_end + delta, periods=need, freq=delta)
    full_df = pd.DataFrame(raw[:need], index=fc_ts, columns=res.names)
    if full_df.index[-1] != res.target_end:
        raise RuntimeError(f"预测输出末步 {full_df.index[-1]} 与目标结束 {res.target_end} 不一致")
    target_df = full_df.loc[res.window_start:res.target_end]
    if len(target_df) != res.steps:
        raise RuntimeError(f"目标窗口覆盖不足：需要 {res.steps} 步，实际 {len(target_df)} 步")
    lead = int(len(full_df) - len(target_df))
    return full_df, target_df, lead, quick_meta


# ---------------------------------------------------------------------------
# 物理约束与多变量一致性纠错
# ---------------------------------------------------------------------------

def _unit_of(name: str, var_meta: dict[str, Any]) -> str:
    return str((var_meta.get(name) or {}).get("unit") or "")


def _var_label(name: str, var_meta: dict[str, Any]) -> str:
    m = var_meta.get(name) or {}
    return str(m.get("description") or m.get("label") or name)


def _default_unit(name: str, var_meta: dict[str, Any], kind: str) -> str:
    unit = _unit_of(name, var_meta)
    if unit:
        return unit
    return {"temperature": "℃", "precipitation": "mm", "humidity": "%",
            "pressure": "hPa", "wind": "m/s"}.get(kind, "")


def _correct_forecast(fc_df: pd.DataFrame, var_meta: dict[str, Any]) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    out = fc_df.copy()
    corrections: list[dict[str, Any]] = []
    for name in out.columns:
        m = var_meta.get(name) or {}
        kind = data_mod.infer_kind(name, m)
        unit = str(m.get("unit") or "").lower()
        s = out[name].astype(float)
        if kind == "precipitation":
            bad = s < 0
            if bad.any():
                corrections.append({"variable": name, "issue": "负降水裁剪为 0", "count": int(bad.sum()),
                                    "before_min": round(float(s[bad].min()), 3)})
                s = s.clip(lower=0)
        elif kind == "humidity":
            bad = (s < 0) | (s > 100)
            if bad.any():
                corrections.append({"variable": name, "issue": "相对湿度裁剪到 [0,100]%", "count": int(bad.sum()),
                                    "before_min": round(float(s.min()), 1), "before_max": round(float(s.max()), 1)})
                s = s.clip(lower=0, upper=100)
        elif kind == "wind":
            bad = s < 0
            if bad.any():
                corrections.append({"variable": name, "issue": "负风速裁剪为 0", "count": int(bad.sum())})
                s = s.clip(lower=0)
        elif kind == "pressure":
            lo = hi = None
            if "hpa" in unit or unit in ("百帕",):
                lo, hi = 300.0, 1150.0
            elif unit in ("pa", "帕"):
                lo, hi = 30000.0, 115000.0
            if lo is not None:
                bad = (s < lo) | (s > hi)
                if bad.any():
                    corrections.append({"variable": name, "issue": f"气压裁剪到 [{lo:g},{hi:g}] {m.get('unit')}",
                                        "count": int(bad.sum()), "before_min": round(float(s.min()), 1),
                                        "before_max": round(float(s.max()), 1)})
                    s = s.clip(lower=lo, upper=hi)
        elif kind == "temperature":
            lo = hi = None
            if "°c" in unit or "℃" in unit or unit in ("c", "celsius"):
                lo, hi = -90.0, 60.0
            elif unit in ("k", "kelvin"):
                lo, hi = 180.0, 340.0
            if lo is not None:
                bad = (s < lo) | (s > hi)
                if bad.any():
                    corrections.append({"variable": name, "issue": f"温度裁剪到 [{lo:g},{hi:g}] {m.get('unit')}",
                                        "count": int(bad.sum()), "before_min": round(float(s.min()), 1),
                                        "before_max": round(float(s.max()), 1)})
                    s = s.clip(lower=lo, upper=hi)
        out[name] = s

    tmax = next((c for c in out.columns if "tmax" in c.lower() or "temperature_2m_max" in c.lower()), None)
    tmin = next((c for c in out.columns if "tmin" in c.lower() or "temperature_2m_min" in c.lower()), None)
    if tmax and tmin:
        swap = out[tmax] < out[tmin]
        if swap.any():
            a = out.loc[swap, tmax].copy()
            out.loc[swap, tmax] = out.loc[swap, tmin]
            out.loc[swap, tmin] = a
            corrections.append({"variable": f"{tmax}/{tmin}", "issue": "最高温低于最低温，已交换二者",
                                "count": int(swap.sum())})
    tavg = next((c for c in out.columns if "tavg" in c.lower()
                 or c.lower() in ("temperature_2m", "temperature_2m_mean")), None)
    if tavg and tmax and tmin:
        low = out[tavg] < out[tmin]
        high = out[tavg] > out[tmax]
        bad = low | high
        if bad.any():
            out.loc[low, tavg] = out.loc[low, tmin]
            out.loc[high, tavg] = out.loc[high, tmax]
            corrections.append({"variable": tavg, "issue": f"平均温越出 [最低温,最高温] 区间，已裁剪到边界",
                                "count": int(bad.sum())})
    return out, corrections


# ---------------------------------------------------------------------------
# 预测摘要
# ---------------------------------------------------------------------------

_CN_WEEK = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _fmt_num(v: Any, nd: int = 1) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(f):
        return "—"
    return f"{f:.{nd}f}"


def _rain_class(v: float, freq: str) -> str:
    if v < 0.1:
        return "无降水"
    if freq == "hour":
        if v >= 20:
            return "暴雨"
        if v >= 10:
            return "大雨"
        if v >= 2.5:
            return "中雨"
        return "小雨/阵雨"
    if v >= 50:
        return "暴雨"
    if v >= 25:
        return "大雨"
    if v >= 10:
        return "中雨"
    return "小雨"


def _fmt_time(ts: pd.Timestamp, freq: str) -> str:
    if freq == "hour":
        return f"{ts.month}月{ts.day}日{ts.hour:02d}时"
    return f"{ts.month}月{ts.day}日"


def _summarize(fc_df: pd.DataFrame, names: list[str], var_meta: dict[str, Any],
               target_kind: str, freq: str, place: str, display: str | None) -> dict[str, Any]:
    kinds = {n: data_mod.infer_kind(n, var_meta.get(n) or {}) for n in names}
    temps = [n for n in names if kinds[n] == "temperature"]
    precips = [n for n in names if kinds[n] == "precipitation"]
    hums = [n for n in names if kinds[n] == "humidity"]
    presses = [n for n in names if kinds[n] == "pressure"]
    nsteps = len(fc_df)
    start, end = fc_df.index[0], fc_df.index[-1]
    stats: dict[str, Any] = {}
    bullets: list[str] = []
    daily: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []

    def default_pref(cands: list[str]) -> str | None:
        for pref in ("tavg", "temperature_2m_mean", "temperature_2m"):
            for c in cands:
                if pref in c.lower():
                    return c
        return cands[0] if cands else None

    tcol = default_pref(temps)
    if tcol:
        s = fc_df[tcol].astype(float)
        stats["temp"] = {"variable": tcol, "label": _var_label(tcol, var_meta),
                         "unit": _default_unit(tcol, var_meta, "temperature"),
                         "mean": float(s.mean()), "min": float(s.min()), "max": float(s.max()),
                         "count": int(len(s))}
    pcol = precips[0] if precips else None
    if pcol:
        s = fc_df[pcol].astype(float)
        rainy = (s >= 0.1)
        stats["precip"] = {"variable": pcol, "label": _var_label(pcol, var_meta),
                           "unit": _default_unit(pcol, var_meta, "precipitation"),
                           "total": float(s.sum()), "max": float(s.max()),
                           "rainy_count": int(rainy.sum()), "count": int(len(s)),
                           "threshold": 0.1, "count_key": "rainy_days" if freq == "day" else "rainy_hours",
                           "max_time": fc_df.index[int(s.to_numpy().argmax())].isoformat()}
        if freq == "hour":
            flags = rainy.to_numpy()
            i = 0
            while i < len(flags):
                if flags[i]:
                    j = i
                    while j + 1 < len(flags) and flags[j + 1]:
                        j += 1
                    runs.append({"start": fc_df.index[i].isoformat(), "end": fc_df.index[j].isoformat(),
                                 "hours": int(j - i + 1)})
                    i = j + 1
                else:
                    i += 1
    for key, cands, kind in (("humidity", hums, "humidity"), ("pressure", presses, "pressure")):
        if cands:
            c = cands[0]
            s = fc_df[c].astype(float)
            stats[key] = {"variable": c, "label": _var_label(c, var_meta),
                          "unit": _default_unit(c, var_meta, kind),
                          "mean": float(s.mean()), "min": float(s.min()), "max": float(s.max()),
                          "count": int(len(s))}

    unit_phrase = f"{start.month}月{start.day}日" + (f" {start.hour:02d}时" if freq == "hour" else "")
    unit_phrase += " 至 " + f"{end.month}月{end.day}日" + (f" {end.hour:02d}时" if freq == "hour" else "")
    span_text = display or (f"未来{nsteps}天" if freq == "day" else f"未来{nsteps}小时")
    headline = f"预计{place}{span_text}（{unit_phrase}）"
    if "temp" in stats:
        t = stats["temp"]
        headline += f"，平均气温约 {t['mean']:.1f}{t['unit']}（{t['min']:.1f}~{t['max']:.1f}）"
    if "precip" in stats:
        p = stats["precip"]
        if p["rainy_count"] > 0:
            headline += f"，累计降水 {p['total']:.1f} {p['unit']}、{p['rainy_count']} {'天' if freq == 'day' else '小时'}有降水"
        elif p["total"] >= 0.05:
            headline += f"，预计无明显降水（累计约 {p['total']:.1f} {p['unit']}，无{'天' if freq == 'day' else '小时'}达到降水阈值）"
        else:
            headline += "，预计无降水"
    if target_kind == "humidity" and "humidity" in stats:
        h = stats["humidity"]
        headline += f"，平均湿度约 {h['mean']:.1f}{h['unit']}"
    elif target_kind == "pressure" and "pressure" in stats:
        pr = stats["pressure"]
        headline += f"，平均气压约 {pr['mean']:.1f} {pr['unit']}"

    if freq == "day":
        if temps:
            t = stats["temp"]
            bullets.append(f"气温：平均 {t['mean']:.1f}{t['unit']}（最低 {t['min']:.1f}，最高 {t['max']:.1f}）。")
        if precips:
            p = stats["precip"]
            if p["rainy_count"]:
                bullets.append(f"降水：累计 {p['total']:.1f} {p['unit']}，有降水 {p['rainy_count']}/{p['count']} 天；"
                               f"最大日降水 {p['max']:.1f} {p['unit']}（{p['max_time'][:10]}）。")
            else:
                bullets.append(f"降水：预计 {p['count']} 天内无有效降水（<0.1 {p['unit']}/日）。")
        if "humidity" in stats:
            h = stats["humidity"]
            bullets.append(f"湿度：平均 {h['mean']:.1f}{h['unit']}。")
        if "pressure" in stats:
            pr = stats["pressure"]
            bullets.append(f"气压：平均 {pr['mean']:.1f} {pr['unit']}。")
        for ts, row in fc_df.iterrows():
            parts: list[str] = []
            if temps:
                if len(temps) == 1:
                    c = temps[0]
                    parts.append(f"{_var_label(c, var_meta)} {_fmt_num(row[c])}{_default_unit(c, var_meta, 'temperature')}")
                else:
                    parts.append("气温 " + " / ".join(
                        f"{_var_label(c, var_meta)} {_fmt_num(row[c])}{_default_unit(c, var_meta, 'temperature')}"
                        for c in temps))
            for c in precips:
                pv = float(row[c])
                parts.append(f"{_var_label(c, var_meta)} {_fmt_num(pv)} {_default_unit(c, var_meta, 'precipitation')}"
                             f"（{_rain_class(pv, 'day')}）")
            if hums:
                parts.append(f"湿度 {_fmt_num(row[hums[0]])}%")
            if presses:
                parts.append(f"气压 {_fmt_num(row[presses[0]])} hPa")
            daily.append({"date": ts.strftime("%Y-%m-%d"), "weekday": _CN_WEEK[ts.weekday()],
                          "values": {n: round(float(row[n]), 3) for n in names},
                          "text": "；".join(parts) or "无可汇报的气象变量"})
        for d in daily:
            bullets.append(f"{d['date']}（{d['weekday']}）：{d['text']}。")
        bullets.append("口径：降水为日累计；小雨 0.1–9.9、中雨 10–24.9、大雨 25–49.9、暴雨 ≥50 mm/日。")
    else:
        if precips:
            p = stats["precip"]
            dry = p["count"] - p["rainy_count"]
            bullets.append(f"降水：累计 {p['total']:.1f} {p['unit']}；达到降水阈值（≥0.1 {p['unit']}/h）{p['rainy_count']} 小时，其余 {dry} 小时未达阈值。")
            if runs:
                longest = max(runs, key=lambda r: r["hours"])
                bullets.append("连续降水时段：" + "；".join(
                    f"{_fmt_time(pd.Timestamp(r['start']), 'hour')}–{_fmt_time(pd.Timestamp(r['end']), 'hour')}（{r['hours']}h）"
                    for r in runs[:6]) + ("…" if len(runs) > 6 else "") + "。")
                bullets.append(f"最长连续降水 {longest['hours']} 小时；"
                               f"≥2.5 {p['unit']}/h 的时段 {int((fc_df[pcol] >= 2.5).sum())} 小时，"
                               f"≥10 {p['unit']}/h 的时段 {int((fc_df[pcol] >= 10).sum())} 小时。")
            else:
                bullets.append("连续降水时段：无。")
        if temps:
            t = stats["temp"]
            bullets.append(f"气温：平均 {t['mean']:.1f}{t['unit']}（最低 {t['min']:.1f}，最高 {t['max']:.1f}）。")
        if "humidity" in stats:
            h = stats["humidity"]
            bullets.append(f"湿度：平均 {h['mean']:.1f}{h['unit']}。")
        if "pressure" in stats:
            pr = stats["pressure"]
            bullets.append(f"气压：平均 {pr['mean']:.1f} {pr['unit']}。")
        dates = sorted(set(fc_df.index.floor("D")))
        for day_ts in dates:
            grp = fc_df[fc_df.index.floor("D") == day_ts]
            bits: list[str] = []
            if precips:
                p = stats["precip"]
                ps = float(grp[pcol].sum())
                rainy_h = int((grp[pcol] >= 0.1).sum())
                bits.append(f"累计降水 {ps:.1f} {p['unit']}（有降水 {rainy_h} 小时）")
            if temps:
                t = stats["temp"]
                bits.append(f"平均气温 {float(grp[tcol].mean()):.1f}{t['unit']}")
            daily.append({"date": day_ts.strftime("%Y-%m-%d"), "weekday": _CN_WEEK[day_ts.weekday()],
                          "values": {}, "text": "；".join(bits) or "—"})
        if daily:
            bullets.append("按自然日聚合：" + "；".join(f"{d['date']}（{d['weekday']}）{d['text']}" for d in daily) + "。")
        bullets.append("口径：以小时为单位时，≥0.1 mm/h 记为有降水，≥2.5 mm/h 为中雨及以上、≥10 mm/h 为大雨及以上；"
                       "模型不预测云量，故只按降水与否描述，不区分“晴/阴”。")
    return {"headline": headline, "bullets": bullets, "stats": stats, "daily": daily,
            "runs": runs, "place": place, "span": span_text, "frequency": freq,
            "start": start.isoformat(), "end": end.isoformat(), "steps": nsteps,
            "target_kind": target_kind, "target": stats.get("precip", {}).get("variable")
            if target_kind == "precipitation" else (tcol if target_kind == "temperature" else None)}


def _review_md(review: dict[str, Any]) -> str:
    ok = bool(review.get("passed"))
    lines = [f"审校结论：**{'通过' if ok else '未通过'}**"
             f"（{review.get('passed_count', 0)}/{review.get('total', 0)} 项检查）", "",
             "| 检查项 | 结果 | 说明 |", "|---|---|---|"]
    for c in review.get("checks") or []:
        note = str(c.get("note") or "").replace("|", "\\|")
        lines.append(f"| {c.get('name')} | {'通过' if c.get('passed') else '未通过'} | {note} |")
    lines += ["", "审校智能体只做独立复算与完整性检查，不替代业务专家对预测结果的解读。"]
    return "\n".join(lines)


def _review_prediction(res: Resolved, fc_df: pd.DataFrame, summary: dict[str, Any],
                       report_body: str, corrections: list[dict[str, Any]],
                       full_df: pd.DataFrame | None = None) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    var_meta = (res.plan.get("dataset") or {}).get("variable_meta") or {}

    def add(name: str, ok: bool, note: str) -> None:
        checks.append({"name": name, "passed": bool(ok), "note": note})

    expected = pd.date_range(res.window_start, periods=res.steps, freq=res.freq_delta)
    time_ok = len(fc_df) == res.steps and fc_df.index.equals(expected)
    add("预测窗口覆盖", time_ok,
        f"应有 {res.steps} 步（{res.window_start.isoformat()} ~ {res.target_end.isoformat()}），"
        f"实际 {len(fc_df)} 步，末步 {fc_df.index[-1].isoformat() if len(fc_df) else '—'}。")
    if full_df is not None:
        hist_end = pd.Timestamp((res.plan.get("coverage") or {}).get("history_end") or res.expected_history_end)
        expected_full = pd.date_range(hist_end + res.freq_delta, end=res.target_end, freq=res.freq_delta)
        full_ok = (len(full_df) > 0 and full_df.index.equals(expected_full)
                   and full_df.loc[res.window_start:res.target_end].index.equals(expected)
                   and not full_df.isna().any().any())
        add("完整序列与衔接", full_ok,
            f"历史截止 {hist_end.isoformat()}，完整预测 {full_df.index[0].isoformat() if len(full_df) else '—'} ~ "
            f"{full_df.index[-1].isoformat() if len(full_df) else '—'} 共 {len(full_df)} 步，"
            f"衔接段 {max(0, len(full_df) - len(fc_df))} 步，目标窗口 {res.steps} 步，无缺失/无跳步。"
            if full_ok else "完整预测序列存在缺步、缺失值或目标窗口未对齐。")
    vals = fc_df[res.names].to_numpy(dtype=float)
    finite_ok = bool(np.isfinite(vals).all())
    add("数值完整性", finite_ok, "所有时间步和变量均为有限数值。" if finite_ok else "存在 NaN/Inf。")
    bad_bounds: list[str] = []
    for name in res.names:
        kind = data_mod.infer_kind(name, var_meta.get(name) or {})
        s = fc_df[name].to_numpy(dtype=float)
        if kind == "precipitation" and (s < -1e-9).any():
            bad_bounds.append(f"{name} 存在负值")
        if kind == "humidity" and ((s < -1e-9) | (s > 100 + 1e-9)).any():
            bad_bounds.append(f"{name} 超出 0–100%")
        if kind == "temperature":
            unit = _unit_of(name, var_meta).lower()
            lo, hi = (-90, 60) if ("°c" in unit or "℃" in unit or unit in ("c", "celsius")) else (180, 340) \
                if unit in ("k", "kelvin") else (None, None)
            if lo is not None and ((s < lo) | (s > hi)).any():
                bad_bounds.append(f"{name} 超出物理范围")
    add("物理范围", not bad_bounds, "通过。" if not bad_bounds else "；".join(bad_bounds))

    stats = summary.get("stats") or {}
    recomp: list[str] = []
    if "precip" in stats:
        p = stats["precip"]
        s = fc_df[p["variable"]].astype(float)
        total, maxv, rainy = float(s.sum()), float(s.max()), int((s >= 0.1).sum())
        if not (math.isclose(total, float(p["total"]), rel_tol=1e-6, abs_tol=1e-3)
                and math.isclose(maxv, float(p["max"]), rel_tol=1e-6, abs_tol=1e-3)
                and rainy == int(p["rainy_count"])):
            recomp.append(f"降水统计不一致（摘要 total={p['total']}, max={p['max']}, count={p['rainy_count']}；"
                          f"复算 total={total:.3f}, max={maxv:.3f}, count={rainy}）")
    for key in ("temp", "humidity", "pressure"):
        if key not in stats:
            continue
        st = stats[key]
        s = fc_df[st["variable"]].astype(float)
        for agg, val in (("mean", float(s.mean())), ("min", float(s.min())), ("max", float(s.max()))):
            if not math.isclose(val, float(st[agg]), rel_tol=1e-6, abs_tol=1e-3):
                recomp.append(f"{key}.{agg} 不一致")
    add("摘要数值复算", not recomp,
        "降水累计/最大/计数与气温（或温湿压）均值极值复算一致。" if not recomp else "；".join(recomp))
    required = ["## 一、预测摘要", "## 二、数据与模型", "## 三、预测数据", "## 四、预测图表",
                "## 五、分析与纠错", "## 六、方法、局限与使用声明", "## 七、审校结论"]
    missing = [m for m in required if m not in report_body]
    add("报告结构", not missing,
        "必需章节齐全。" if not missing else "缺少章节：" + "、".join(missing))
    trace_ok = isinstance(corrections, list) and all(
        isinstance(c, dict) and c.get("variable") and c.get("issue") and isinstance(c.get("count"), int)
        for c in corrections)
    add("纠错记录可追溯", trace_ok,
        "未触发物理纠错，记录为空。" if not corrections and trace_ok
        else (f"已记录 {len(corrections)} 条纠错，均带变量/问题/数量。" if trace_ok else "纠错记录缺字段。"))
    passed_count = sum(1 for c in checks if c["passed"])
    return {"passed": passed_count == len(checks), "passed_count": passed_count,
            "total": len(checks), "checks": checks, "agent": "reviewer",
            "summary": "独立复算与结构检查" + ("全部通过" if passed_count == len(checks) else "存在未通过项")}


# ---------------------------------------------------------------------------
# 图表与报告
# ---------------------------------------------------------------------------

def _md_table(fc_df: pd.DataFrame, names: list[str], var_meta: dict[str, Any], freq: str,
              phases: pd.Series | None = None) -> str:
    headers = ["时间"] + (["阶段"] if phases is not None else [])
    for n in names:
        kind = data_mod.infer_kind(n, var_meta.get(n) or {})
        unit = _default_unit(n, var_meta, kind)
        headers.append(f"{_var_label(n, var_meta)}（{unit}）" if unit else _var_label(n, var_meta))
    lines = ["| " + " | ".join(headers) + " |",
             "|" + "|".join(["---"] * len(headers)) + "|"]
    fmt = "%Y-%m-%d %H:%M" if freq == "hour" else "%Y-%m-%d"
    for ts, row in fc_df.iterrows():
        cells = [ts.strftime(fmt)]
        if phases is not None:
            cells.append(str(phases.loc[ts]) if ts in phases.index else "")
        cells += [_fmt_num(row[n], 2 if abs(float(row[n])) < 10 else 1) for n in names]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _chart_history_points(history_df: pd.DataFrame, target: str, freq: str) -> list[dict[str, Any]]:
    """动态交互图表用的历史观测点（只取目标变量，保持与静态报告图一致的时间跨度）。"""
    if target not in history_df.columns:
        return []
    hist = history_df[target].dropna()
    hist = hist.tail(96 if freq == "hour" else 60)
    points: list[dict[str, Any]] = []
    for ts, value in hist.items():
        try:
            num = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(num):
            continue
        points.append({"time": pd.Timestamp(ts).isoformat(), "value": round(num, 3)})
    return points


_CHART_DATA_CACHE: dict[str, dict[str, Any]] = {}


def prediction_chart_data(row: dict[str, Any]) -> dict[str, Any]:
    """返回交互图所需的全量数据（历史点 + 目标/单位/频率/窗口）。

    新预测已把历史点随结果落库；旧预测没有该字段时按原始问题回读本地数据补齐，
    不重新训练，也不改动既有预测结果。
    """
    pred_id = str(row.get("id") or "")
    result = row.get("result") or {}
    existing = result.get("chart_data")
    if isinstance(existing, dict) and existing.get("history") is not None:
        return existing
    if pred_id and pred_id in _CHART_DATA_CACHE:
        return _CHART_DATA_CACHE[pred_id]
    target_meta = result.get("target") or {}
    target_key = str(target_meta.get("variable") or "")
    freq = str((result.get("window") or {}).get("freq") or "")
    history_end = (result.get("window") or {}).get("history_end") or (result.get("data") or {}).get("history_end")
    payload: dict[str, Any] = {
        "target": target_key,
        "label": str(target_meta.get("label") or target_key),
        "unit": str(target_meta.get("unit") or ""),
        "freq": freq,
        "window_start": (result.get("window") or {}).get("start"),
        "history_end": history_end,
        "history": [],
    }
    try:
        params = dict(row.get("params") or {})
        params["online"] = False
        res = resolve_prediction(str(row.get("question") or ""), params)
        train_df = _training_frame(res)
        if not target_key:
            target_key = res.target
            payload["target"] = target_key
            payload["label"] = str(target_meta.get("label") or target_key)
        if not freq:
            freq = res.freq
            payload["freq"] = freq
        if history_end:
            try:
                train_df = train_df[train_df.index <= pd.Timestamp(history_end)]
            except (TypeError, ValueError):
                pass
        payload["history"] = _chart_history_points(train_df, target_key, freq)
    except Exception:
        # 旧预测的数据源已变动等情况下，前端仍可只展示预测曲线；不阻断页面。
        payload["history"] = []
    if pred_id:
        _CHART_DATA_CACHE[pred_id] = payload
    return payload


def _make_prediction_chart(res: Resolved, history_df: pd.DataFrame, full_df: pd.DataFrame, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    target = res.target if res.target in full_df.columns else res.names[0]
    hist = history_df[target].dropna()
    hist = hist.tail(96 if res.freq == "hour" else 60)
    fig, ax = plt.subplots(figsize=(9, 3.2), dpi=120)
    ax.plot(hist.index, hist.to_numpy(dtype=float), color="#64748b", lw=1.2, label="history")
    forecast = full_df[target].astype(float)
    if len(hist):
        # 用历史最后一个观测点作为预测曲线的锚点，确保曲线连续且在数据上完整衔接
        bridge_idx = pd.DatetimeIndex([hist.index[-1]]).append(forecast.index)
        bridge_vals = np.concatenate([[float(hist.iloc[-1])], forecast.to_numpy(dtype=float)])
        ax.plot(bridge_idx, bridge_vals, color="#0f766e", lw=2.0, label="forecast")
    else:
        ax.plot(forecast.index, forecast.to_numpy(dtype=float), color="#0f766e", lw=2.0, label="forecast")
    if res.window_start > full_df.index[0]:
        ax.axvspan(full_df.index[0], res.window_start - res.freq_delta, color="#f59e0b", alpha=0.10,
                   label="lead-in")
    ax.axvline(res.window_start, color="#94a3b8", ls="--", lw=0.8)
    ax.set_title(f"{target} forecast ({res.freq})")
    ax.set_xlabel("time")
    ax.set_ylabel("value")
    ax.grid(alpha=0.25)
    ax.legend(loc="best")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _build_report_body(res: Resolved, summary: dict[str, Any], fc_df: pd.DataFrame,
                       corrections: list[dict[str, Any]], data_info: dict[str, Any],
                       model_info: dict[str, Any], hardware: dict[str, Any], timing: dict[str, Any],
                       chart_url: str | None, pred_id: str, chart_error: str = "",
                       full_df: pd.DataFrame | None = None) -> str:
    plan = res.plan
    var_meta = (plan.get("dataset") or {}).get("variable_meta") or {}
    cat = plan.get("model", {}).get("catalog") or {}
    warnings = list(dict.fromkeys(
        [str(w) for w in (plan.get("warnings") or [])] +
        [str(w) for w in (data_info.get("warnings") or [])]
    ))
    hw = hardware or {}
    t = plan.get("target") or {}
    full = full_df if full_df is not None else fc_df
    lead_steps = max(0, len(full) - len(fc_df))
    source_info = plan.get("source") or {}
    quick = (plan.get("mode") or {}).get("id") == "quick"
    lines: list[str] = [
        "# 气象预测报告：" + str(plan.get("title") or ""), "",
        f"> 任务编号：`{pred_id}` ｜ 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", "",
        "## 一、预测摘要", "", f"**{summary.get('headline')}**", "",
    ]
    lines += ["- " + b for b in (summary.get("bullets") or [])]
    lines += [
        "", "## 二、数据与模型", "",
        f"- **数据集**：{res.dataset.get('name')}（`{res.dataset.get('id')}`）",
        f"- **地点与频率**：{summary.get('place')}；{'逐小时' if res.freq == 'hour' else '逐日'}",
        f"- **变量**：{'、'.join(res.names)}；目标变量：`{res.target}`（{t.get('label', '—')}）",
        f"- **训练数据**：系统内保存的数据，{data_info.get('training_rows', '—')} 行，"
        f"{data_info.get('training_start', '—')} ~ {data_info.get('training_end', '—')}",
        f"- **数据源**：{source_info.get('source') or '—'}（`{source_info.get('source_key') or '—'}`）；"
        f"同源最新观测截止 {data_info.get('history_end', '—')}。",
        f"- **推理上下文**：{data_info.get('inference_source', '—')}，"
        f"{data_info.get('history_start', '—')} ~ {data_info.get('history_end', '—')}",
        f"- **模型架构**：{model_info.get('architecture')}（{model_info.get('mode')}）；模型键 `{res.model_key}`",
        f"- **模型处理说明**：{model_info.get('upgrade_note') or '—'}",
        f"- **输入/输出形式**：输入为最近 {plan['window']['lookback']} 个时间步的 "
        f"{len(res.names)} 变量窗口（{', '.join(res.names)}），输出为未来 {plan['window']['horizon']} 步同变量序列。",
    ]
    if cat:
        lines += [
            f"- **模型文献/代码**：{cat.get('paper_title') or '—'}"
            f"（{cat.get('paper_url') or '—'}）；代码：{cat.get('code_url') or '—'}"
            f"；资料查询时间：{cat.get('query_time') or '—'}",
            f"- **模型资料中的输入/输出格式**：{cat.get('input_format') or '—'} / {cat.get('output_format') or '—'}",
        ]
    lines += [
        f"- **硬件评估**：{'本地可运行' if hw.get('supported') else '本地硬件不足'}；"
        f"参数估算 {hw.get('params_estimate', '—')}，内存估算 {hw.get('estimated_memory_gb', '—')} GB，"
        f"预计训练 {hw.get('estimated_train_seconds', '—')} s，预计推理 {hw.get('estimated_infer_seconds', '—')} s；"
        f"CPU {hw.get('cpu_count', '—')} 核，可用内存 {hw.get('available_memory_gb', '—')} GB",
        f"- **耗时**：总 {timing.get('total_seconds', '—')} s；训练 {timing.get('training_seconds', '—')} s；"
        f"推理 {timing.get('inference_seconds', '—')} s；大模型相似权重耗时 {timing.get('analog_llm_seconds', '—')} s。",
    ]
    if quick:
        lines.append(f"- **大模型预测方法**：{model_info.get('method_label') or '—'}；"
                     f"候选窗口 {model_info.get('candidates_considered', '—')} 个，选中 {model_info.get('top_k', '—')} 个；"
                     f"季节窗口 ±90 天；不训练、不保存模型参数，数值来自候选历史片段加权。")
    if hw.get("fallback_reason"):
        lines.append(f"- **硬件回退原因**：{hw.get('fallback_reason')}")
    if data_info.get("online_note"):
        lines.append(f"- **在线数据说明**：{data_info.get('online_note')}")
    if warnings:
        lines += ["", "**提示与警告**"] + ["- " + str(w) for w in warnings[:12]]
    lines += [
        "", "## 三、预测数据", "",
        f"**完整预测序列**：{full.index[0].isoformat()} ~ {full.index[-1].isoformat()}，共 {len(full)} 步"
        f"（历史截止 {res.plan.get('coverage', {}).get('history_end') or '—'}，"
        f"其中衔接段 {lead_steps} 步、目标窗口 {res.steps} 步 {summary.get('start')} ~ {summary.get('end')}）。"
        f"步长：{'1 小时' if res.freq == 'hour' else '1 日'}。", "",
        _md_table(full, res.names, var_meta, res.freq,
                  phases=pd.Series(["衔接" if ts < res.window_start else "目标" for ts in full.index],
                                   index=full.index)),
    ]
    lines += ["", "## 四、预测图表", ""]
    if chart_url:
        lines += [f"![预测曲线]({chart_url})", "", f"图表接口：`{chart_url}`。"]
    else:
        lines.append(f"图表生成失败：{chart_error or '未知原因'}；预测数据表仍然有效。")
    lines += ["", "## 五、分析与纠错", ""]
    if corrections:
        lines.append("预测结果先经过物理边界检查与多变量一致性纠错，本次触发以下调整：")
        lines += ["- " + f"`{c.get('variable')}`：{c.get('issue')}（{c.get('count')} 个时间步）"
                  for c in corrections]
    else:
        lines.append("- 未触发物理边界/一致性纠错：变量均在合理范围内，且最高温不低于最低温、"
                     "平均温位于最高/最低温区间内。")
    lines += [
        "",
        "- **模型侧后处理**：只做物理范围裁剪与最高/最低/平均温一致性约束，未进行人工挑选或事后调参。",
        "- **完整序列与覆盖**：预测从数据源最新观测的下一步开始，保留从历史截止到目标窗口起点的衔接段，"
        "不以滚动外推掩盖数据缺口；若单轮 horizon 无法覆盖目标结束，运行会明确失败并提示缩短范围或检查同源数据。",
        "- **多变量一致性**：同一时间步的各变量由同一个多变量模型联合输出；"
        "温度偏高但同时降水的情形不会被规则直接否定，而由模型学习变量相关结构并接受物理边界复核。",
        "", "## 六、方法、局限与使用声明", "",
        "- 本地训练与推理优先；云端训练/远程服务器调用接口仅保留，本版本不执行云端任务。",
        "- 模型只预测给定数据支持的变量，不生成云量、天气现象、能见度、风向等未建模字段。",
        "- 降水“有/无”按阈值判断：日累计 ≥0.1 mm 记为有降水；小时降水 ≥0.1 mm/h 记为有降水。",
        "- 训练集与推理上下文来自同一数据源（同源刷新成功则都用刷新源，失败则都回退同一个本地源）；"
        "不会混用不同来源的历史数据。",
        "- 预测存在误差，长 horizon 误差会扩大；结果用于研究与辅助判断，不替代官方气象预报和业务决策。",
        "", "## 七、审校结论", "", "<!--review-->", "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 运行、入队与模型清单
# ---------------------------------------------------------------------------

def run_prediction(pred_id: str) -> None:
    _ensure_dirs()
    row = get_prediction(pred_id)
    if not row or row.get("status") == "completed":
        return
    started = time.perf_counter()
    steps = _prediction_steps()
    lease_ctx = None
    lease_info: dict[str, Any] = {}

    def _release_lease() -> None:
        nonlocal lease_ctx
        ctx = lease_ctx
        lease_ctx = None
        if ctx is not None:
            try:
                ctx.__exit__(None, None, None)
            except Exception as le:  # noqa: BLE001
                lease_info.setdefault("warnings", []).append(f"释放 GPU 租约异常：{le}")

    def mark(key: str, status: str, message: str = "", progress: float | None = None,
             stage: str | None = None, extra: dict[str, Any] | None = None) -> None:
        for s in steps:
            if s.get("key") == key:
                s["status"] = status
                s["message"] = message
                if extra is not None:
                    s.update(extra)
                break
        fields: dict[str, Any] = {"steps_json": steps}
        if progress is not None:
            fields["progress"] = progress
        if stage is not None:
            fields["stage"] = stage
        _update_prediction(pred_id, **fields)

    _update_prediction(pred_id, status="running", stage="规划", progress=3, steps_json=steps,
                       error=None, finished_at=None)
    try:
        question = row.get("question") or ""
        params = row.get("params") or {}
        res = resolve_prediction(question, params)
        plan = res.plan
        quick = res.mode == "quick"
        mode_label = "大模型预测" if quick else "模型训练"
        mark("plan", "done", f"已解析预测范围、同源数据与{mode_label}方案", 8, "规划")
        warnings = list(plan.get("warnings") or [])
        coverage = plan.get("coverage") or {}
        var_meta = plan["dataset"]["variable_meta"]
        place = data_mod.detect_city(question, res.dataset) or str(res.dataset.get("name") or "").split(" ")[0][:12]

        # 训练与推理共用 resolve 时得到的同一份同源数据（不再单独拼接在线窗口）
        train_df = _training_frame(res)
        if len(train_df) < 12:
            raise ValueError("清洗后的同源训练数据不足 12 行，无法训练或做相似曲线预测")
        source_info = plan.get("source") or {}
        source_label = f"{source_info.get('source') or 'local'}:{res.source_key}"
        data_info: dict[str, Any] = {
            "training_source": source_label,
            "training_rows": int(len(train_df)),
            "training_start": train_df.index[0].isoformat(),
            "training_end": train_df.index[-1].isoformat(),
            "inference_source": source_label,
            "history_start": train_df.index[0].isoformat(),
            "history_end": train_df.index[-1].isoformat(),
            "online_note": str(source_info.get("note") or ""),
            "online_url": source_info.get("url"),
            "source": source_info,
            "lead_steps": int((plan.get("coverage") or {}).get("lead_steps") or 0),
            "warnings": [],
        }
        mark("fetch", "running", "校验同源数据与覆盖范围…", 14, "获取同源数据")
        if not coverage.get("ok"):
            raise ValueError(coverage.get("message") or "数据覆盖不足：历史数据截止过早，无法覆盖目标结束；"
                                                       "请启用/检查同源在线刷新或缩短预测范围。")
        if len(train_df) < res.lookback + 1:
            raise ValueError(f"同源历史数据仅 {len(train_df)} 行，少于推理所需 lookback+1={res.lookback + 1}")
        history_df = train_df
        mark("fetch", "done",
             f"同源数据截止 {history_df.index[-1].isoformat()}，来源 {source_label}，"
             f"目标结束 {res.target_end.isoformat()}",
             24, "获取同源数据")

        mark("train", "running",
             "准备大模型预测所需的历史同季相似片段（不训练模型）…" if quick else "检查已训练模型或执行 Adam+L1 迭代训练/网格搜索…",
             28, "大模型预测" if quick else "模型训练")
        model_plan = plan["model"]
        requested = str(model_plan.get("requested_architecture") or "DLinear")
        arch = "Analog" if quick else str(model_plan.get("architecture") or requested)
        train_ui = {"last": 0.0}

        def _train_progress(payload: dict[str, Any]) -> None:
            """把 engine 的训练回调转成前端可消费的 steps.train 进度。"""
            if quick:
                return
            event = str(payload.get("event") or "epoch")
            cand = max(1, int(payload.get("candidate") or 1))
            total = max(1, int(payload.get("total") or 1))
            epoch = int(payload.get("epoch") or 0)
            max_epochs = int(payload.get("max_epochs") or 0)
            now = time.perf_counter()
            if event != "candidate_start" and not payload.get("early_stopped") and now - train_ui["last"] < 0.08:
                return
            train_ui["last"] = now
            frac = (epoch / max_epochs) if (max_epochs > 0 and epoch > 0) else 0.0
            overall = max(0.0, min(1.0, ((cand - 1) + frac) / total))
            pct = round(28 + 27 * overall, 1)
            info = {
                "candidate": cand, "total": total,
                "lookback": int(payload.get("lookback") or 0),
                "kernel": int(payload.get("kernel") or 0),
                "architecture": str(payload.get("architecture") or requested),
                "epoch": epoch, "max_epochs": max_epochs,
                "train_mae_z": payload.get("train_mae_z"),
                "val_mae_z": payload.get("val_mae_z"),
                "best_epoch": payload.get("best_epoch"),
                "early_stopped": bool(payload.get("early_stopped")),
                "percent": round(overall * 100, 1),
            }
            msg = f"正在模型训练 · 候选 {cand}/{total} · lookback={info['lookback']}"
            if info["architecture"] == "DLinear":
                msg += f" · kernel={info['kernel']}"
            if event != "candidate_start" and epoch > 0:
                msg = f"正在模型训练 · 候选 {cand}/{total} · 第 {epoch}/{max_epochs} 轮"
                if info["val_mae_z"] is not None:
                    msg += f" · 验证 MAE {info['val_mae_z']:.4f}"
                if info["early_stopped"]:
                    msg += " · 早停"
            mark("train", "running", msg, pct, "模型训练", extra={"train": info})

        weights: dict[str, np.ndarray] | None = None
        meta: dict[str, Any] | None = None
        reused = trained = False
        replaced_from: str | None = None
        upgrade_note = ""
        force = bool(res.params.get("force_retrain") or res.params.get("retrain"))
        quick_meta: dict[str, Any] = {}
        if quick:
            reason = (plan.get("mode") or {}).get("reason") or ""
            upgrade_note = "大模型预测：不训练模型、不保存参数；由大模型凭经验从同季 ±90 天历史相似片段挑选并加权得到预测。" + (
                f"（自动改用大模型预测的原因：{reason}）" if reason else "")
        else:
            # 训练/推理需要独占 GPU：仅等待本系统内的 LLM 租约结束；不主动卸载/装回外部本地 LLM 插件
            try:
                lease_ctx = gpu_arbiter.ARBITER.prediction_lease(
                    pred_id, priority=float(res.params.get("priority") or 6),
                    timeout_s=1800.0)
                lease_info = lease_ctx.__enter__()
            except TimeoutError as e:
                raise RuntimeError(f"GPU 正被本地 LLM 任务占用，等待超时：{e}") from e
            if lease_info.get("unloaded_llm"):
                mark("train", "running", "已让本地 LLM 让出显存，取得 GPU 独占后开始模型训练…", 28, "模型训练")
            for w in lease_info.get("warnings") or []:
                warnings.append(str(w))
            existing = res.existing
            if model_plan.get("reuse") and existing:
                weights, meta = existing
                arch = str(meta.get("architecture") or arch)
                reused = True
                upgrade_note = "命中同源同输入格式的已训练模型，直接复用（未重新训练）。"
            elif model_plan.get("upgrade_candidate") and existing and not force:
                cand = _train_one(res, train_df, requested, progress_cb=_train_progress)
                _enrich_model_meta(cand, res, train_df, plan["hardware"])
                cand_mae = _target_mae(cand.get("meta"), res.target)
                old_mae = _target_mae(existing[1], res.target)
                if cand_mae is not None and old_mae is not None and cand_mae < old_mae * (1 - UPGRADE_THRESHOLD):
                    engine.save_model(cand, res.model_dir)
                    weights, meta = cand["weights"], cand["meta"]
                    arch = str(cand["architecture"])
                    trained = True
                    replaced_from = existing[1].get("architecture")
                    upgrade_note = (f"候选 {arch} 验证集目标 MAE={cand_mae:.4f} 低于现有 {old_mae:.4f} 的 "
                                    f"{(1 - UPGRADE_THRESHOLD) * 100:.0f}% 门限，已替换保存。")
                else:
                    weights, meta = existing
                    arch = str(meta.get("architecture") or arch)
                    reused = True
                    upgrade_note = (f"候选验证集 MAE={_fmt_num(cand_mae, 3)} 未达到替换门限"
                                    f"（现有 MAE={_fmt_num(old_mae, 3)}，需降低 {int(UPGRADE_THRESHOLD * 100)}%），"
                                    "保留现有模型。")
            else:
                cand = _train_one(res, train_df, requested, progress_cb=_train_progress)
                if existing:
                    replaced_from = existing[1].get("architecture")
                _enrich_model_meta(cand, res, train_df, plan["hardware"])
                engine.save_model(cand, res.model_dir)
                weights, meta = cand["weights"], cand["meta"]
                arch = str(cand["architecture"])
                trained = True
                upgrade_note = "按请求重新训练并覆盖保存模型（同源数据、Adam+L1 早停、网格搜索）。" if existing else \
                    "首次用同源数据训练并保存模型（Adam+L1 早停、网格搜索）。"
        state = {"architecture": arch, "weights": weights, "meta": meta,
                 "mode": "quick" if quick else "train", "top_k": 5}
        if quick:
            model_info: dict[str, Any] = {
                "architecture": "Analog", "mode": "大模型预测（不训练）",
                "reused": False, "trained": False, "replaced_from": None,
                "upgrade_note": upgrade_note, "model_key": res.model_key,
                "model_dir": str(res.model_dir), "params": 0,
                "lookback": res.lookback, "horizon": res.horizon,
                "val_metrics": None, "train_metrics": None, "trained_at": None,
            }
        else:
            model_info = {
                "architecture": arch,
                "mode": "复用已有模型" if reused else "本次训练",
                "reused": reused, "trained": trained, "replaced_from": replaced_from,
                "upgrade_note": upgrade_note, "model_key": res.model_key, "model_dir": str(res.model_dir),
                "params": (meta or {}).get("params"), "val_metrics": (meta or {}).get("val_metrics"),
                "train_metrics": (meta or {}).get("train_metrics"),
                "trained_at": (meta or {}).get("trained_at"),
                "lookback": (meta or {}).get("lookback"), "horizon": (meta or {}).get("horizon"),
                "trainer": (meta or {}).get("trainer"),
                "tuning": (meta or {}).get("tuning"),
            }
        mark("train", "done", upgrade_note, 55, "模型训练/复用")

        mark("forecast", "running", "执行单轮完整预测并检查连续性与覆盖…", 60, "预测推理")
        infer_started = time.perf_counter()
        full_df, fc_df, lead, quick_meta = _forecast_horizon(res, state, history_df, warnings)
        infer_seconds = round(time.perf_counter() - infer_started, 3)
        _release_lease()
        if quick:
            model_info.update({
                "mode": "大模型预测（不训练）",
                "method": quick_meta.get("method"),
                "method_label": quick_meta.get("method_label"),
                "top_k": quick_meta.get("top_k"),
                "candidates_considered": quick_meta.get("candidates_considered"),
                "season_window_days": quick_meta.get("season_window_days"),
                "anchor": quick_meta.get("anchor"),
                "neighbors": quick_meta.get("neighbors"),
                "weights": quick_meta.get("weights"),
                "llm": quick_meta.get("llm"),
                "lookback": quick_meta.get("lookback", res.lookback),
                "horizon": quick_meta.get("horizon", res.horizon),
            })
        full_df, corrections = _correct_forecast(full_df, var_meta)
        fc_df = full_df.loc[res.window_start:res.target_end].copy()
        lead = int(len(full_df) - len(fc_df))
        data_info["lead_steps"] = lead
        data_info["warnings"] = warnings
        mark("forecast", "done",
             f"完整预测 {full_df.index[0].isoformat()} ~ {full_df.index[-1].isoformat()}"
             f"（共 {len(full_df)} 步 = 衔接 {lead} 步 + 目标 {res.steps} 步）",
             76, "预测推理")

        mark("report", "running", "生成连续预测图表、完整数据表、摘要与 Markdown 报告…", 80, "生成报告")
        summary = _summarize(fc_df, res.names, var_meta, res.target_kind, res.freq, place, res.req.get("display"))
        chart_path: Path | None = prediction_chart_path(pred_id)
        chart_url: str | None = None
        chart_error = ""
        try:
            _make_prediction_chart(res, history_df, full_df, chart_path)
            chart_url = f"/api/predictions/{pred_id}/chart"
        except Exception as e:  # noqa: BLE001
            chart_error = f"{type(e).__name__}: {e}"
            chart_path = None
        timing = {
            "total_seconds": round(time.perf_counter() - started, 2),
            "training_seconds": float((meta or {}).get("training_seconds") or 0.0),
            "inference_seconds": infer_seconds,
            "analog_llm_seconds": float(quick_meta.get("elapsed_seconds") or 0.0) if quick else 0.0,
            "rollout_cycles": 0,
            "lead_steps": lead,
            "full_steps": int(len(full_df)),
            "target_steps": int(res.steps),
        }
        body = _build_report_body(res, summary, fc_df, corrections, data_info, model_info,
                                  plan["hardware"], timing, chart_url, pred_id, chart_error,
                                  full_df=full_df)
        review = _review_prediction(res, fc_df, summary, body, corrections, full_df=full_df)
        report_md = body.replace("<!--review-->", _review_md(review))
        report_path = PREDICTION_REPORT_DIR / f"{pred_id}-forecast.md"
        report_path.write_text(report_md, encoding="utf-8")
        # v0.7 预测报告归档进知识库：可见性继承数据集分类（仅显式 public 数据集才公开，其余私有）
        kb_doc_id = None
        try:
            kb_doc = kb.archive_report(
                str(row.get("title") or row.get("question") or f"预测报告 {pred_id}")[:200], report_md,
                dataset_id=res.dataset.get("id"), tags=[res.target] if res.target else [], source="report")
            kb_doc_id = kb_doc.get("id")
        except Exception:  # noqa: BLE001
            kb_doc_id = None

        cols = [{
            "key": n, "label": _var_label(n, var_meta),
            "unit": _default_unit(n, var_meta, data_mod.infer_kind(n, var_meta.get(n) or {})),
            "role": "target" if n == res.target else "auxiliary",
            "kind": data_mod.infer_kind(n, var_meta.get(n) or {}),
        } for n in res.names]
        phase_series = pd.Series(["lead" if ts < res.window_start else "target" for ts in full_df.index],
                                 index=full_df.index)
        out_csv = full_df.copy()
        out_csv.insert(0, "phase", phase_series)
        out_csv.index.name = "time"
        out_csv.to_csv(prediction_csv_path(pred_id), encoding="utf-8-sig")
        rows_full: list[dict[str, Any]] = []
        rows_target: list[dict[str, Any]] = []
        for ts, row_v in full_df.iterrows():
            entry = {"time": ts.isoformat(), "phase": str(phase_series.loc[ts]),
                     "values": {n: round(float(row_v[n]), 3) for n in res.names}}
            rows_full.append(entry)
            if ts >= res.window_start:
                rows_target.append(entry)
        forecast_obj = {
            "columns": cols, "rows": rows_full,
            "history_end": history_df.index[-1].isoformat(),
            "target_window": {"start": res.window_start.isoformat(), "end": res.target_end.isoformat(),
                              "steps": res.steps, "freq": res.freq},
            "lead_steps": lead, "full_steps": len(rows_full),
            "note": "rows 为完整预测序列（phase=lead 为历史截止到目标窗口的衔接段，phase=target 为目标窗口），"
                    "从数据源最新观测的下一步连续覆盖到用户目标结束，不含滚动外推或缺口。",
        }
        prediction_json_path(pred_id).write_text(
            json.dumps(forecast_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        mark("report", "done", f"报告已生成：{report_path.name}", 86, "生成报告")
        mark("review", "running", "独立复算、核对连续性与证据链…", 90, "审校")
        review_ok = bool(review.get("passed"))
        mark("review", "done" if review_ok else "error",
             f"{review.get('passed_count')}/{review.get('total')} 项通过", 97, "审校")
        result = {
            "version": engine.MODEL_VERSION,
            "headline": summary["headline"],
            "summary": summary,
            "window": {"start": res.window_start.isoformat(), "end": res.target_end.isoformat(),
                       "steps": res.steps, "freq": res.freq, "offset_days": res.offset_days,
                       "requested_display": res.req.get("display"), "rolled_cycles": 0,
                       "full_start": full_df.index[0].isoformat(), "full_end": full_df.index[-1].isoformat(),
                       "full_steps": int(len(full_df)), "lead_steps": lead,
                       "history_end": history_df.index[-1].isoformat()},
            "dataset": {"id": res.dataset.get("id"), "name": res.dataset.get("name")},
            "target": plan["target"], "variables": res.names,
            "forecast": {"columns": cols, "rows": rows_target, "lead_steps": lead,
                         "history_end": history_df.index[-1].isoformat()},
            "forecast_full": {"columns": cols, "rows": rows_full, "lead_steps": lead,
                              "history_end": history_df.index[-1].isoformat()},
            "chart_data": {
                "target": res.target,
                "label": str((plan.get("target") or {}).get("label") or res.target),
                "unit": str((plan.get("target") or {}).get("unit") or ""),
                "freq": res.freq,
                "history": _chart_history_points(history_df, res.target, res.freq),
                "window_start": res.window_start.isoformat(),
                "history_end": history_df.index[-1].isoformat(),
            },
            "lead": {"steps": lead, "start": full_df.index[0].isoformat(),
                     "end": (res.window_start - res.freq_delta).isoformat() if lead > 0 else None},
            "coverage": coverage,
            "mode": plan.get("mode"),
            "source": source_info,
            "chart_url": chart_url, "chart_error": chart_error,
            "report_url": f"/api/predictions/{pred_id}/report",
            "report_path": str(report_path),
            "csv_url": f"/api/predictions/{pred_id}/csv",
            "json_url": f"/api/predictions/{pred_id}/json",
            "review": review, "model": model_info, "data": data_info,
            "kb_doc_id": kb_doc_id,
            "hardware": plan["hardware"], "timings": timing, "warnings": warnings,
            "gpu_arbitration": lease_info,
            "corrections": corrections, "catalog": plan["model"].get("catalog"),
            "generated_at": datetime.now().isoformat(timespec="seconds"),
        }
        stored_result = to_storage_refs(result)
        _update_prediction(pred_id, status="completed", stage="完成", progress=100, steps_json=steps,
                           result_json=stored_result, error=None, model_key=res.model_key,
                           report_path=stored_result.get("report_path"), finished_at=utcnow())
        record_event(pred_id, "prediction.completed", f"预测完成：{summary['headline']}",
                     {"prediction_id": pred_id, "model": arch, "steps": res.steps,
                      "mode": "quick" if quick else "train", "lead_steps": lead})
    except Exception as e:  # noqa: BLE001
        _release_lease()
        err = f"{type(e).__name__}: {e}"
        for s in steps:
            if s.get("status") in {"running", "pending"}:
                s["status"] = "error" if s.get("status") == "running" else "pending"
                if s.get("status") == "error":
                    s["message"] = err[:300]
        _update_prediction(pred_id, status="failed", stage="失败", error=err[:1000],
                           steps_json=steps, finished_at=utcnow())
        record_event(pred_id, "prediction.failed", "预测失败",
                     {"prediction_id": pred_id, "error": err[:500]})


def enqueue_prediction(question: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    _ensure_dirs()
    init_db()
    res = resolve_prediction(question, params)
    pred_id = new_id("pred")
    steps = _prediction_steps()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO predictions (id,title,question,params_json,status,stage,progress,steps_json,result_json,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (pred_id, res.plan["title"], question or "", json.dumps(params or {}, ensure_ascii=False),
             "queued", "排队中", 0, json.dumps(steps, ensure_ascii=False), "{}", utcnow()))
    PRED_EXECUTOR.submit(run_prediction, pred_id)
    return {"id": pred_id, "title": res.plan["title"], "plan": res.plan}


def list_models(limit: int = 200) -> list[dict[str, Any]]:
    """已训练模型列表：并集（磁盘文件 + 持久注册表），删除文件不会悄然抹掉历史。"""
    from .. import assets
    entries: list[dict[str, Any]] = []
    try:
        assets.sync_models()
        registry = assets.model_registry()
    except Exception:
        registry = {}
    if MODELS_DIR.exists():
        for meta_file in MODELS_DIR.glob("*/meta.json"):
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            key = meta.get("model_key") or meta_file.parent.name
            entries.append({
                "model_key": key,
                "architecture": meta.get("architecture"),
                "names": meta.get("names") or [],
                "lookback": meta.get("lookback"), "horizon": meta.get("horizon"),
                "params": meta.get("params"), "trained_at": meta.get("trained_at"),
                "val_metrics": meta.get("val_metrics"),
                "dataset_name": meta.get("dataset_name"), "dataset_id": meta.get("dataset_id"),
                "freq": meta.get("freq"), "target": meta.get("target"),
                "paper_title": meta.get("paper_title"), "paper_url": meta.get("paper_url"),
                "code_url": meta.get("code_url"), "query_time": meta.get("query_time"),
                "dir": str(meta_file.parent), "status": "present", "available": True,
            })
    seen = {e["model_key"] for e in entries}
    for key, meta in registry.items():
        if key in seen:
            continue
        entries.append({
            "model_key": key, "architecture": meta.get("architecture"),
            "names": meta.get("names") or [], "lookback": meta.get("lookback"),
            "horizon": meta.get("horizon"), "params": meta.get("params"),
            "trained_at": meta.get("trained_at"), "val_metrics": meta.get("val_metrics"),
            "dataset_name": meta.get("dataset_name"), "dataset_id": meta.get("dataset_id"),
            "freq": meta.get("freq"), "target": meta.get("target"),
            "dir": meta.get("dir"), "status": "missing", "available": False,
            "missing_reason": meta.get("registry_error") or "模型文件缺失",
        })
    entries.sort(key=lambda x: str(x.get("trained_at") or ""), reverse=True)
    return entries[:limit]
