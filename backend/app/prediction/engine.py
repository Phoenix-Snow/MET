"""纯 NumPy 的轻量时间序列预测引擎。

- DLinear：移动平均分解（趋势/季节）+ 每通道线性头，Adam + L1 迭代训练，验证集早停。
- NLinear：减去序列末值后的线性基线，同样用 Adam + L1 迭代训练与早停。
- fit_model：按频率对 lookback / kernel 候选做网格搜索，自动选验证集目标变量 MAE 最低的配置。
- Analog：在更早历史中寻找相似曲线，供“大模型预测（不训练）”使用（同季筛选在 service）。

不引入 torch；权重以 npz 保存，推理可在 CPU 上毫秒级完成。
"""
from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np


MODEL_VERSION = "0.5.1"
TRAINER = "adam_l1"
DEFAULT_MAX_EPOCHS = 120
DEFAULT_PATIENCE = 12
DEFAULT_LR = 0.02
DEFAULT_WEIGHT_DECAY = 1e-4


def moving_average(x: np.ndarray, kernel: int) -> np.ndarray:
    """沿时间轴（axis=1）做 edge-padding 的居中移动平均。x: (N, L, C)。"""
    k = max(1, int(kernel) | 1)
    if k == 1:
        return x.copy()
    pad = k // 2
    xp = np.pad(x, ((0, 0), (pad, pad), (0, 0)), mode="edge")
    c = np.cumsum(xp, axis=1)
    c = np.concatenate([np.zeros((x.shape[0], 1, x.shape[2]), dtype=x.dtype), c], axis=1)
    return (c[:, k:, :] - c[:, :-k, :]) / k


def _augment(x: np.ndarray) -> np.ndarray:
    return np.concatenate([x, np.ones((x.shape[0], 1), dtype=x.dtype)], axis=1)


def _augment3(x: np.ndarray) -> np.ndarray:
    """给 (N, L, C) 的每个通道拼接截距列，返回 (N, L+1, C)。"""
    return np.concatenate([x, np.ones((x.shape[0], 1, x.shape[2]), dtype=x.dtype)], axis=1)


def build_windows(series_z: np.ndarray, lookback: int, horizon: int) -> tuple[np.ndarray, np.ndarray]:
    """从已标准化序列 (T,C) 构造滑动窗口 X (N,L,C), Y (N,H,C)。"""
    t, c = series_z.shape
    total = lookback + horizon
    if t < total:
        raise ValueError(f"序列长度 {t} 不足以构造 lookback={lookback} + horizon={horizon} 的窗口")
    view = np.lib.stride_tricks.sliding_window_view(series_z, total, axis=0)
    # sliding_window_view(axis=0) with window total gives (T-total+1, C, total)
    view = np.moveaxis(view, 2, 1)  # (N, total, C)
    x = np.ascontiguousarray(view[:, :lookback, :])
    y = np.ascontiguousarray(view[:, lookback:, :])
    return x, y


def _metrics_original(y_true: np.ndarray, y_pred: np.ndarray, mean: np.ndarray, std: np.ndarray,
                       names: list[str]) -> dict[str, Any]:
    """按变量计算还原量纲后的 MAE / RMSE / MAPE（整体，所有窗口和预测步）。"""
    out: dict[str, Any] = {"per_variable": [], "mae": None, "rmse": None}
    try:
        yt = y_true * std + mean
        yp = y_pred * std + mean
        for i, name in enumerate(names):
            diff = yp[:, :, i] - yt[:, :, i]
            mae = float(np.mean(np.abs(diff)))
            rmse = float(np.sqrt(np.mean(diff ** 2)))
            denom = np.where(np.abs(yt[:, :, i]) > 1e-6, np.abs(yt[:, :, i]), np.nan)
            mape = float(np.nanmean(np.abs(diff) / denom) * 100.0) if np.isfinite(denom).any() else None
            out["per_variable"].append({"variable": name, "mae": round(mae, 4), "rmse": round(rmse, 4),
                                         "mape_pct": None if mape is None else round(mape, 2)})
        out["mae"] = round(float(np.mean(np.abs((yp - yt)))), 4)
        out["rmse"] = round(float(np.sqrt(np.mean((yp - yt) ** 2))), 4)
    except Exception:
        pass
    return out


def _split_windows(x: np.ndarray, y: np.ndarray, val_ratio: float = 0.15):
    n = x.shape[0]
    val_n = int(round(n * val_ratio))
    if n < 8 or val_n < 2:
        return x, y, None, None
    cut = n - val_n
    return x[:cut], y[:cut], x[cut:], y[cut:]


def _standardize(series_raw: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    series = np.asarray(series_raw, dtype=np.float64)
    mean = np.nanmean(series, axis=0)
    mean = np.where(np.isfinite(mean), mean, 0.0)
    std = np.nanstd(series, axis=0)
    std = np.where(np.isfinite(std) & (std > 1e-8), std, 1.0)
    z = np.nan_to_num((series - mean) / std, nan=0.0, posinf=0.0, neginf=0.0)
    return z, mean, std


def _adam_update(w: np.ndarray, m: np.ndarray, v: np.ndarray, grad: np.ndarray, step: int,
                 lr: float, beta1: float = 0.9, beta2: float = 0.999, eps: float = 1e-8):
    m = beta1 * m + (1.0 - beta1) * grad
    v = beta2 * v + (1.0 - beta2) * (grad * grad)
    m_hat = m / (1.0 - beta1 ** step)
    v_hat = v / (1.0 - beta2 ** step)
    w = w - lr * m_hat / (np.sqrt(v_hat) + eps)
    return w, m, v


def train_dlinear(series_raw: np.ndarray, names: list[str], lookback: int, horizon: int,
                  kernel: int = 7, alpha: float = DEFAULT_WEIGHT_DECAY, *,
                  max_epochs: int = DEFAULT_MAX_EPOCHS, patience: int = DEFAULT_PATIENCE,
                  lr: float = DEFAULT_LR, weight_decay: float | None = None,
                  seed: int = 0,
                  progress_cb: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """训练 DLinear：Adam + L1 迭代训练，验证集早停，不做事后重拟合。

    alpha / weight_decay 为 L2 正则系数（兼容旧参数名 alpha）。
    """
    started = time.perf_counter()
    wd = float(alpha if weight_decay is None else weight_decay)
    series = np.asarray(series_raw, dtype=np.float64)
    t, c = series.shape
    z, mean, std = _standardize(series)
    x, y = build_windows(z, lookback, horizon)
    x_tr, y_tr, x_va, y_va = _split_windows(x, y)
    k = max(1, int(kernel) | 1)
    if k > lookback:
        k = max(1, (lookback // 2) | 1)
    ma_tr = moving_average(x_tr, k)
    seasonal_tr = _augment3(x_tr - ma_tr)
    trend_tr = _augment3(ma_tr)
    n_tr = y_tr.shape[0]
    n_va = y_va.shape[0] if y_va is not None else 0

    w_s = np.zeros((c, lookback + 1, horizon), dtype=np.float64)
    w_t = np.zeros((c, lookback + 1, horizon), dtype=np.float64)
    m_s = np.zeros_like(w_s); v_s = np.zeros_like(w_s)
    m_t = np.zeros_like(w_t); v_t = np.zeros_like(w_t)
    decay_mask = np.ones((lookback + 1, 1), dtype=np.float64)
    decay_mask[-1, 0] = 0.0

    def _forward(xx: np.ndarray) -> np.ndarray:
        ma = moving_average(xx, k)
        fs = _augment3(xx - ma)
        ft = _augment3(ma)
        out = np.zeros((xx.shape[0], horizon, c), dtype=np.float64)
        for ch in range(c):
            out[:, :, ch] = fs[:, :, ch] @ w_s[ch] + ft[:, :, ch] @ w_t[ch]
        return out

    best_score = float("inf")
    best_epoch = 0
    best_w_s = w_s.copy()
    best_w_t = w_t.copy()
    bad = 0
    stopped_early = False
    loss_history: list[dict[str, float]] = []
    epochs_run = 0
    for epoch in range(1, max_epochs + 1):
        epochs_run = epoch
        pred_tr = np.zeros((n_tr, horizon, c), dtype=np.float64)
        for ch in range(c):
            pred_tr[:, :, ch] = seasonal_tr[:, :, ch] @ w_s[ch] + trend_tr[:, :, ch] @ w_t[ch]
        train_score = float(np.mean(np.abs(pred_tr - y_tr))) if n_tr else 0.0
        scale = 1.0 / max(1, n_tr * horizon)
        for ch in range(c):
            dy = np.sign(pred_tr[:, :, ch] - y_tr[:, :, ch]) * scale
            g_s = seasonal_tr[:, :, ch].T @ dy + wd * w_s[ch] * decay_mask
            g_t = trend_tr[:, :, ch].T @ dy + wd * w_t[ch] * decay_mask
            w_s[ch], m_s[ch], v_s[ch] = _adam_update(w_s[ch], m_s[ch], v_s[ch], g_s, epoch, lr)
            w_t[ch], m_t[ch], v_t[ch] = _adam_update(w_t[ch], m_t[ch], v_t[ch], g_t, epoch, lr)
        if not (np.isfinite(w_s).all() and np.isfinite(w_t).all() and np.isfinite(train_score)):
            raise RuntimeError("训练出现非有限数值（NaN/Inf），已中止")
        if x_va is not None:
            val_score = float(np.mean(np.abs(_forward(x_va) - y_va)))
        else:
            val_score = train_score
        loss_history.append({"epoch": epoch, "train_mae_z": round(train_score, 5),
                             "val_mae_z": round(val_score, 5)})
        improved = val_score < best_score - 1e-4
        if improved:
            best_score = val_score
            best_epoch = epoch
            best_w_s = w_s.copy()
            best_w_t = w_t.copy()
            bad = 0
        else:
            bad += 1
            if bad >= patience:
                stopped_early = True
        if progress_cb is not None:
            try:
                progress_cb({
                    "epoch": int(epoch), "max_epochs": int(max_epochs),
                    "epochs_run": int(epochs_run),
                    "train_mae_z": round(train_score, 5), "val_mae_z": round(val_score, 5),
                    "best_epoch": int(best_epoch),
                    "best_val_mae_z": round(float(best_score), 5),
                    "early_stopped": bool(stopped_early), "improved": bool(improved),
                })
            except Exception:
                pass
        if stopped_early:
            break
    w_s, w_t = best_w_s, best_w_t
    ma_all = moving_average(x, k)
    pred_all = np.zeros((x.shape[0], horizon, c), dtype=np.float64)
    for ch in range(c):
        pred_all[:, :, ch] = _augment3(x - ma_all)[:, :, ch] @ w_s[ch] + _augment3(ma_all)[:, :, ch] @ w_t[ch]
    tr_pred = pred_all[:n_tr]
    va_pred = pred_all[n_tr:] if n_va else None
    train_metrics = _metrics_original(y_tr, tr_pred, mean, std, names)
    val_metrics = _metrics_original(y_va, va_pred, mean, std, names) if va_pred is not None else None
    elapsed = round(time.perf_counter() - started, 3)
    params = int(c * 2 * (lookback + 1) * horizon)
    return {
        "architecture": "DLinear",
        "weights": {"w_s": w_s, "w_t": w_t},
        "meta": {
            "architecture": "DLinear",
            "version": MODEL_VERSION,
            "trainer": TRAINER,
            "names": list(names),
            "lookback": int(lookback),
            "horizon": int(horizon),
            "kernel": int(k),
            "alpha": float(wd),
            "n_channels": int(c),
            "n_windows": int(x.shape[0]),
            "n_train_windows": int(n_tr),
            "n_val_windows": int(n_va),
            "params": params,
            "input_mean": mean.tolist(),
            "input_std": std.tolist(),
            "train_metrics": train_metrics,
            "val_metrics": val_metrics,
            "training": {
                "optimizer": "Adam", "loss": "L1", "weight_decay": float(wd),
                "lr": float(lr), "max_epochs": int(max_epochs), "epochs_run": int(epochs_run),
                "patience": int(patience), "best_epoch": int(best_epoch),
                "best_val_mae_z": round(float(best_score), 5),
                "early_stopped": bool(stopped_early), "refit_after_early_stop": False,
                "seed": int(seed), "loss_history": loss_history,
            },
            "trained_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "training_seconds": elapsed,
        },
    }


def predict_dlinear(weights: dict[str, np.ndarray], meta: dict[str, Any],
                    history_raw: np.ndarray) -> np.ndarray:
    """用 DLinear 权重对紧接在 history 之后的 horizon 步做直接预测，返回原始量纲 (H,C)。"""
    lookback = int(meta["lookback"])
    horizon = int(meta["horizon"])
    kernel = int(meta["kernel"])
    mean = np.asarray(meta["input_mean"], dtype=np.float64)
    std = np.asarray(meta["input_std"], dtype=np.float64)
    hist = np.asarray(history_raw, dtype=np.float64)
    if hist.shape[0] < lookback:
        pad = np.repeat(hist[:1], lookback - hist.shape[0], axis=0)
        hist = np.concatenate([pad, hist], axis=0)
    hist = hist[-lookback:]
    hist = np.nan_to_num(hist, nan=0.0, posinf=0.0, neginf=0.0)
    z = (hist - mean) / std
    x = z[None, :, :]
    ma = moving_average(x, kernel)
    seasonal = x - ma
    trend = ma
    out = np.zeros((1, horizon, hist.shape[1]), dtype=np.float64)
    w_s, w_t = weights["w_s"], weights["w_t"]
    for ch in range(hist.shape[1]):
        out[:, :, ch] = (_augment(seasonal[:, :, ch]) @ w_s[ch] + _augment(trend[:, :, ch]) @ w_t[ch])
    return out[0] * std + mean


def train_nlinear(series_raw: np.ndarray, names: list[str], lookback: int, horizon: int,
                  alpha: float = DEFAULT_WEIGHT_DECAY, *,
                  max_epochs: int = DEFAULT_MAX_EPOCHS, patience: int = DEFAULT_PATIENCE,
                  lr: float = DEFAULT_LR, weight_decay: float | None = None,
                  seed: int = 0,
                  progress_cb: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """训练 NLinear：Adam + L1 迭代训练，验证集早停，不做事后重拟合。"""
    started = time.perf_counter()
    wd = float(alpha if weight_decay is None else weight_decay)
    series = np.asarray(series_raw, dtype=np.float64)
    t, c = series.shape
    z, mean, std = _standardize(series)
    x, y = build_windows(z, lookback, horizon)
    x_tr, y_tr, x_va, y_va = _split_windows(x, y)
    n_tr = x_tr.shape[0]
    n_va = x_va.shape[0] if x_va is not None else 0
    last_tr = x_tr[:, -1:, :]
    f_tr = _augment3(x_tr - last_tr)  # (N, L+1, C)
    w = np.zeros((c, lookback + 1, horizon), dtype=np.float64)
    m = np.zeros_like(w); v = np.zeros_like(w)
    decay_mask = np.ones((lookback + 1, 1), dtype=np.float64)
    decay_mask[-1, 0] = 0.0

    def _predict(xx: np.ndarray) -> np.ndarray:
        last = xx[:, -1:, :]
        xx_shift = _augment3(xx - last)
        out = np.zeros((xx.shape[0], horizon, c), dtype=np.float64)
        for ch in range(c):
            out[:, :, ch] = xx_shift[:, :, ch] @ w[ch] + last[:, 0, ch:ch + 1]
        return out

    best_score = float("inf")
    best_epoch = 0
    best_w = w.copy()
    bad = 0
    stopped_early = False
    loss_history: list[dict[str, float]] = []
    epochs_run = 0
    for epoch in range(1, max_epochs + 1):
        epochs_run = epoch
        pred_tr = np.zeros((n_tr, horizon, c), dtype=np.float64)
        for ch in range(c):
            pred_tr[:, :, ch] = f_tr[:, :, ch] @ w[ch] + last_tr[:, 0, ch:ch + 1]
        train_score = float(np.mean(np.abs(pred_tr - y_tr))) if n_tr else 0.0
        scale = 1.0 / max(1, n_tr * horizon)
        for ch in range(c):
            dy = np.sign(pred_tr[:, :, ch] - y_tr[:, :, ch]) * scale
            g = f_tr[:, :, ch].T @ dy + wd * w[ch] * decay_mask
            w[ch], m[ch], v[ch] = _adam_update(w[ch], m[ch], v[ch], g, epoch, lr)
        if not (np.isfinite(w).all() and np.isfinite(train_score)):
            raise RuntimeError("训练出现非有限数值（NaN/Inf），已中止")
        if x_va is not None:
            val_score = float(np.mean(np.abs(_predict(x_va) - y_va)))
        else:
            val_score = train_score
        loss_history.append({"epoch": epoch, "train_mae_z": round(train_score, 5),
                             "val_mae_z": round(val_score, 5)})
        improved = val_score < best_score - 1e-4
        if improved:
            best_score = val_score
            best_epoch = epoch
            best_w = w.copy()
            bad = 0
        else:
            bad += 1
            if bad >= patience:
                stopped_early = True
        if progress_cb is not None:
            try:
                progress_cb({
                    "epoch": int(epoch), "max_epochs": int(max_epochs),
                    "epochs_run": int(epochs_run),
                    "train_mae_z": round(train_score, 5), "val_mae_z": round(val_score, 5),
                    "best_epoch": int(best_epoch),
                    "best_val_mae_z": round(float(best_score), 5),
                    "early_stopped": bool(stopped_early), "improved": bool(improved),
                })
            except Exception:
                pass
        if stopped_early:
            break
    w = best_w
    pred_all = np.zeros((x.shape[0], horizon, c), dtype=np.float64)
    for ch in range(c):
        last_all = x[:, -1:, :]
        pred_all[:, :, ch] = _augment3(x - last_all)[:, :, ch] @ w[ch] + last_all[:, 0, ch:ch + 1]
    tr_pred = pred_all[:n_tr]
    va_pred = pred_all[n_tr:] if n_va else None
    train_metrics = _metrics_original(y_tr, tr_pred, mean, std, names)
    val_metrics = _metrics_original(y_va, va_pred, mean, std, names) if va_pred is not None else None
    elapsed = round(time.perf_counter() - started, 3)
    return {
        "architecture": "NLinear",
        "weights": {"w": w},
        "meta": {
            "architecture": "NLinear",
            "version": MODEL_VERSION,
            "trainer": TRAINER,
            "names": list(names),
            "lookback": int(lookback),
            "horizon": int(horizon),
            "alpha": float(wd),
            "n_channels": int(c),
            "n_windows": int(x.shape[0]),
            "n_train_windows": int(n_tr),
            "n_val_windows": int(n_va),
            "params": int(c * (lookback + 1) * horizon),
            "input_mean": mean.tolist(),
            "input_std": std.tolist(),
            "train_metrics": train_metrics,
            "val_metrics": val_metrics,
            "training": {
                "optimizer": "Adam", "loss": "L1", "weight_decay": float(wd),
                "lr": float(lr), "max_epochs": int(max_epochs), "epochs_run": int(epochs_run),
                "patience": int(patience), "best_epoch": int(best_epoch),
                "best_val_mae_z": round(float(best_score), 5),
                "early_stopped": bool(stopped_early), "refit_after_early_stop": False,
                "seed": int(seed), "loss_history": loss_history,
            },
            "trained_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "training_seconds": elapsed,
        },
    }


def predict_nlinear(weights: dict[str, np.ndarray], meta: dict[str, Any],
                    history_raw: np.ndarray) -> np.ndarray:
    lookback = int(meta["lookback"])
    horizon = int(meta["horizon"])
    mean = np.asarray(meta["input_mean"], dtype=np.float64)
    std = np.asarray(meta["input_std"], dtype=np.float64)
    hist = np.asarray(history_raw, dtype=np.float64)
    if hist.shape[0] < lookback:
        pad = np.repeat(hist[:1], lookback - hist.shape[0], axis=0)
        hist = np.concatenate([pad, hist], axis=0)
    hist = np.nan_to_num(hist[-lookback:], nan=0.0, posinf=0.0, neginf=0.0)
    z = (hist - mean) / std
    last = z[-1:, :]
    shift = _augment3(z[None, :, :] - last[None, :, :])[0]
    w = weights["w"]
    out = np.zeros((horizon, hist.shape[1]), dtype=np.float64)
    for ch in range(hist.shape[1]):
        out[:, ch] = shift[:, ch] @ w[ch] + last[0, ch]
    return out * std + mean


def _target_metric(meta: dict[str, Any]) -> float | None:
    for key in ("val_metrics", "train_metrics"):
        vm = (meta or {}).get(key) or {}
        for item in vm.get("per_variable") or []:
            if item.get("mae") is not None:
                return float(item["mae"])
        if vm.get("mae") is not None:
            return float(vm["mae"])
    return None


def fit_model(architecture: str, series_raw: np.ndarray, names: list[str], freq: str, horizon: int,
              *, lookback_candidates: list[int] | None = None, kernel_candidates: list[int] | None = None,
              max_epochs: int = DEFAULT_MAX_EPOCHS, patience: int = DEFAULT_PATIENCE,
              lr: float = DEFAULT_LR, weight_decay: float = DEFAULT_WEIGHT_DECAY,
              seed: int = 0,
              progress_cb: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """网格搜索 + 迭代训练：自动选择验证集目标变量 MAE 最低的超参数组。

    names 的第一个变量视为目标变量；所有候选训练全部来自传入的同一份数据源序列。
    """
    arch = "NLinear" if str(architecture).lower() == "nlinear" else "DLinear"
    series = np.asarray(series_raw, dtype=np.float64)
    t = series.shape[0]
    if freq == "hour":
        lbs = lookback_candidates or [48, 96]
        ks = kernel_candidates or [15, 25]
    else:
        lbs = lookback_candidates or [30, 60]
        ks = kernel_candidates or [3, 7]
    feasible: list[int] = []
    for lb in sorted(set(int(x) for x in lbs if int(x) > 0)):
        if t >= lb + horizon + 12:
            feasible.append(lb)
    if not feasible:
        lb = max(4, min(max(lbs), t - horizon - 8))
        if t < lb + horizon + 4:
            raise ValueError(f"历史数据仅 {t} 行，不足以训练（至少需要 lookback+horizon+4 行）；请缩短 horizon 或使用大模型预测")
        feasible = [lb]
    plans: list[tuple[int, int]] = []
    for lb in feasible:
        klist = [0] if arch == "NLinear" else sorted(set(int(x) | 1 for x in ks if int(x) > 0))
        for k in klist:
            kernel = k if arch == "NLinear" else max(1, min(k, lb if lb % 2 == 1 else lb - 1))
            if arch == "DLinear" and kernel < 1:
                kernel = 1
            plans.append((lb, kernel))
    total_candidates = max(1, len(plans))
    _cb = progress_cb
    candidates: list[dict[str, Any]] = []
    best: dict[str, Any] | None = None
    best_key: tuple[float, int, int] | None = None
    for ci, (lb, kernel) in enumerate(plans, 1):
        def _notify(payload: dict[str, Any], ci: int = ci, lb: int = lb, kernel: int = kernel) -> None:
            if _cb is None:
                return
            try:
                _cb({"candidate": ci, "total": total_candidates, "lookback": int(lb),
                     "kernel": int(kernel) if arch == "DLinear" else 0,
                     "architecture": arch, **payload})
            except Exception:
                pass

        _notify({"event": "candidate_start", "epoch": 0, "max_epochs": int(max_epochs)})
        inner_cb = _notify if _cb is not None else None
        if True:
            rec: dict[str, Any] = {"lookback": lb, "horizon": int(horizon), "architecture": arch}
            if arch == "DLinear":
                rec["kernel"] = int(kernel)
            try:
                if arch == "NLinear":
                    out = train_nlinear(series, names, lb, horizon, weight_decay=weight_decay,
                                        max_epochs=max_epochs, patience=patience, lr=lr, seed=seed,
                                        progress_cb=inner_cb)
                else:
                    out = train_dlinear(series, names, lb, horizon, kernel=kernel, weight_decay=weight_decay,
                                        max_epochs=max_epochs, patience=patience, lr=lr, seed=seed,
                                        progress_cb=inner_cb)
            except Exception as e:  # noqa: BLE001
                rec["error"] = f"{type(e).__name__}: {e}"
                candidates.append(rec)
                continue
            score = _target_metric(out["meta"])
            if score is None:
                rec["error"] = "缺少验证/训练指标"
                candidates.append(rec)
                continue
            tr = out["meta"].get("training") or {}
            rec.update({"val_target_mae": round(float(score), 4),
                        "epochs_run": tr.get("epochs_run"), "best_epoch": tr.get("best_epoch"),
                        "early_stopped": tr.get("early_stopped"),
                        "training_seconds": out["meta"].get("training_seconds")})
            candidates.append(rec)
            key = (float(score), lb, kernel)
            if best_key is None or key < best_key:
                best_key = key
                best = out
    if best is None:
        raise RuntimeError("所有候选超参数配置均训练失败：" + "；".join(str(c.get("error")) for c in candidates))
    meta = best.setdefault("meta", {})
    sel = {k: meta.get(k) for k in ("architecture", "lookback", "horizon", "kernel", "params") if meta.get(k) is not None}
    meta["tuning"] = {
        "method": "lookback × kernel 网格搜索 + Adam/L1 早停",
        "selection_metric": "验证集目标变量 MAE（首个变量，还原量纲）；无验证集时用训练 MAE",
        "candidates": candidates,
        "selected": sel,
        "selected_val_mae": None if best_key is None else round(best_key[0], 4),
    }
    return best


def analog_forecast(series_raw: np.ndarray, names: list[str], lookback: int, horizon: int,
                    top_k: int = 5, focus_channel: int | None = None) -> dict[str, Any]:
    """最基础的相似曲线法：标准化后按欧氏距离找历史相似片段，取其后的未来片段均值。

    返回结构与 DLinear/NLinear 兼容（meta 中 architecture=Analog）。
    """
    started = time.perf_counter()
    series = np.asarray(series_raw, dtype=np.float64)
    series = np.nan_to_num(series, nan=0.0, posinf=0.0, neginf=0.0)
    t, c = series.shape
    if t < 16:
        raise ValueError("历史数据不足 16 个时间步，无法做相似曲线回退")
    mean = np.mean(series, axis=0)
    std = np.std(series, axis=0)
    std = np.where(std > 1e-8, std, 1.0)
    z = (series - mean) / std
    l_use = max(6, min(int(lookback), t // 3))
    h_max = t - l_use - 1
    h_use = max(1, min(int(horizon), h_max))
    if h_use < 2:
        raise ValueError("历史数据太短，无法构造相似片段回退")
    max_start = t - l_use - h_use
    query = z[-l_use:]
    if max_start < 1:
        raise ValueError("历史数据太短，无法构造相似片段回退")
    windows = np.lib.stride_tricks.sliding_window_view(z[:max_start + l_use + h_use], l_use, axis=0)
    windows = np.moveaxis(windows, 2, 1)[: max_start + 1]
    if focus_channel is not None and 0 <= focus_channel < c:
        diff = windows[:, :, :] - query
        dist = np.sqrt(np.sum((diff ** 2) * np.where(np.arange(c) == focus_channel, 2.0, 1.0), axis=(1, 2)))
    else:
        diff = windows - query
        dist = np.sqrt(np.sum(diff ** 2, axis=(1, 2)))
    valid_idx = np.where(np.arange(max_start + 1) + l_use <= t - l_use)[0]
    if len(valid_idx) == 0:
        valid_idx = np.arange(max_start + 1)
    order = valid_idx[np.argsort(dist[valid_idx])][: max(1, int(top_k))]
    futures = []
    for idx in order:
        futures.append(series[idx + l_use: idx + l_use + h_use])
    fut = np.stack(futures, axis=0)
    pred = np.mean(fut, axis=0)
    elapsed = round(time.perf_counter() - started, 3)
    return {
        "architecture": "Analog",
        "weights": {},
        "meta": {
            "architecture": "Analog",
            "version": MODEL_VERSION,
            "names": list(names),
            "lookback": int(l_use),
            "horizon": int(h_use),
            "top_k": int(len(order)),
            "n_channels": int(c),
            "neighbors": [int(i) for i in order],
            "neighbor_dates": [],
            "params": 0,
            "trained_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "training_seconds": 0.0,
        },
        "forecast": pred,
        "elapsed": elapsed,
    }


def analog_predict(meta: dict[str, Any], history_raw: np.ndarray) -> np.ndarray:
    """基于 analog 的元数据，使用最近 history 预测（返回原始量纲 (meta.horizon, C)）。"""
    out = analog_forecast(history_raw, meta.get("names", []), int(meta["lookback"]), int(meta["horizon"]),
                          top_k=int(meta.get("top_k", 5)))
    return out["forecast"]


def save_model(result: dict[str, Any], directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    arrays = {k: np.asarray(v) for k, v in result.get("weights", {}).items()}
    if arrays:
        np.savez_compressed(directory / "weights.npz", **arrays)
    (directory / "meta.json").write_text(json.dumps(result.get("meta", {}), ensure_ascii=False, indent=2),
                                         encoding="utf-8")


def load_model(directory: Path) -> tuple[dict[str, np.ndarray], dict[str, Any]] | None:
    meta_path = directory / "meta.json"
    if not meta_path.exists():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        weights: dict[str, np.ndarray] = {}
        npz = directory / "weights.npz"
        if npz.exists():
            with np.load(npz, allow_pickle=False) as z:
                weights = {k: z[k] for k in z.files}
        return weights, meta
    except Exception:
        return None
