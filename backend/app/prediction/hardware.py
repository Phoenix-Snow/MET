"""本地硬件能力评估：决定走本地训练/推理，还是降级到相似历史曲线（analog）。"""
from __future__ import annotations

import math
import os
from typing import Any

from ..catalog import system_profile


MAX_LOCAL_PARAMS = 20_000_000
MIN_AVAILABLE_GB = 0.6
MIN_CPU = 2


def _available_memory_gb() -> float | None:
    try:
        import psutil  # type: ignore

        return round(psutil.virtual_memory().available / (1024 ** 3), 2)
    except Exception:
        return None


def assess_hardware(lookback: int, horizon: int, channels: int, n_windows: int,
                    architecture: str = "DLinear", need_training: bool = True) -> dict[str, Any]:
    """评估本地硬件是否支持本次训练/推理。

    我们的 DLinear/NLinear 是纯 NumPy CPU 实现（不依赖 GPU / PyTorch），因此规则聚焦
    于 CPU 核数、可用内存、参数规模与训练窗口规模；GPU 仅作为信息展示（未来云端/深度模型可用）。
    """
    profile = system_profile()
    cpu = profile.get("cpu_count") or os.cpu_count() or 1
    available_gb = _available_memory_gb()
    total_gb = profile.get("memory_gb")
    c = max(1, int(channels))
    if architecture == "DLinear":
        params = c * 2 * (lookback + 1) * horizon
    elif architecture == "NLinear":
        params = c * (lookback + 1) * horizon
    else:
        params = 0
    # 训练时主要数组内存（窗口特征 + 分解副本 + Gram 矩阵）粗估
    est_bytes = n_windows * lookback * c * 8 * 6 + (lookback + 1) ** 2 * 8 * 8 + params * 8
    est_gb = round(est_bytes / (1024 ** 3), 3)
    reasons: list[str] = []
    warnings: list[str] = []
    if cpu < MIN_CPU:
        reasons.append(f"CPU 核数 {cpu} 低于本地训练最低要求 {MIN_CPU}")
    if architecture not in ("DLinear", "NLinear", "Analog"):
        reasons.append(f"未知模型架构 {architecture}")
    if need_training and params > MAX_LOCAL_PARAMS:
        reasons.append(f"参数量 {params:,} 超过本地训练上限 {MAX_LOCAL_PARAMS:,}")
    if available_gb is not None and available_gb < max(MIN_AVAILABLE_GB, est_gb * 1.5):
        reasons.append(f"可用内存 {available_gb:.2f} GB 不足以安全训练（估算需要 {max(MIN_AVAILABLE_GB, est_gb * 1.5):.2f} GB）")
    if est_gb > 2.0:
        warnings.append(f"训练数组估算 {est_gb:.2f} GB，内存压力较大")
    if profile.get("gpu"):
        warnings.append(f"检测到 GPU（{profile.get('gpu_name')}），当前轻量模型按 CPU 即可运行；GPU 留给未来深度模型或云端")
    supported = len(reasons) == 0
    # 粗略训练时间估算（秒）：基于 NumPy 线性代数经验，用于运行前提示
    est_train = 0.0
    if need_training and supported and architecture in ("DLinear", "NLinear"):
        branch_factor = 2.0 if architecture == "DLinear" else 1.0
        ops = n_windows * (lookback + 1) ** 2 * c * branch_factor * 2.0
        est_train = round(max(0.3, ops / 2.5e8), 1)
    est_infer = round(0.05 + lookback * horizon * c * 1e-6, 2)
    return {
        "supported": supported,
        "need_training": need_training,
        "architecture": architecture,
        "params_estimate": int(params),
        "n_windows_estimate": int(n_windows),
        "estimated_memory_gb": est_gb,
        "estimated_train_seconds": est_train,
        "estimated_infer_seconds": est_infer,
        "cpu_count": cpu,
        "available_memory_gb": available_gb,
        "total_memory_gb": total_gb,
        "gpu": bool(profile.get("gpu")),
        "gpu_name": profile.get("gpu_name"),
        "reasons": reasons,
        "warnings": warnings,
        "fallback": None if supported else "analog",
        "fallback_reason": ("本地硬件不满足轻量模型训练条件，改用最基础的相似历史曲线回退：在更早历史中寻找当前曲线最相似的片段，取其后续走势作为预测。"
                            if not supported else None),
    }
