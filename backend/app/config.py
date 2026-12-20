"""全局路径与服务配置（独立运行，不依赖 DSH）。"""
from __future__ import annotations

import os
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    """读取项目根目录或 backend 目录下的 .env（不覆盖已有环境变量）。"""
    for env_path in (BASE_DIR / ".env", BASE_DIR / "backend" / ".env"):
        if not env_path.exists():
            continue
        try:
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key:
                    os.environ.setdefault(key, value)
        except Exception:
            pass


_load_dotenv()

DATA_DIR = Path(os.environ.get("MET_DATA_DIR", BASE_DIR / "data"))
RUNTIME_DIR = Path(os.environ.get("MET_RUNTIME_DIR", BASE_DIR / "runtime"))
WAREHOUSE_DIR = RUNTIME_DIR / "warehouse"
ARTIFACT_DIR = RUNTIME_DIR / "artifacts"
REPORT_DIR = RUNTIME_DIR / "reports"
UPLOAD_DIR = RUNTIME_DIR / "uploads"
FRONTEND_DIR = Path(__file__).resolve().parents[1] / "frontend"
META_DB = RUNTIME_DIR / "meta.sqlite"

HOST = os.environ.get("MET_HOST", "127.0.0.1")
PORT = int(os.environ.get("MET_PORT", "8765"))

# 可选的 AI 助手（任何兼容 OpenAI /chat/completions 的服务）
AI_BASE_URL = os.environ.get("MET_AI_BASE_URL", "").strip()
AI_API_KEY = os.environ.get("MET_AI_API_KEY", "").strip()
AI_MODEL = os.environ.get("MET_AI_MODEL", "").strip()
AI_CONFIG_FILE = RUNTIME_DIR / "ai_config.json"

# 智能助手的模型来源：local（本机 LLM）/ api（云端 OpenAI 兼容接口）/ none（不调用 LLM）
ASSISTANT_CONFIG_FILE = RUNTIME_DIR / "assistant_config.json"
ASSISTANT_MODES = ("local", "api", "none")
ASSISTANT_MODE_LABELS = {"local": "本地 LLM", "api": "API LLM", "none": "不调用 LLM"}
ASSISTANT_MODE_ENV = os.environ.get("MET_ASSISTANT_MODE", "").strip().lower()
DEFAULT_LOCAL_STRATEGY = "fixed_spark_1_7b"
LOCAL_STRATEGIES = (
    {
        "id": "fixed_spark_1_7b",
        "label": "固定 Spark 1.7B Q4_K_M",
        "desc": "按显存上限自动计算上下文长度，不需要额外的上下文压缩工具。",
    },
    {
        "id": "hardware_adaptive",
        "label": "硬件自适应（Spark 1.7B / 4B Q5_K_M / 4B IQ4_XS）",
        "desc": "按显存 + 上下文预算选择模型；上下文达到 80% 时自动压缩，需要同时启用压缩工具。",
    },
)

# v0.6 本地 LLM（兼容 OpenAI 协议的本机服务，默认对接 DSH local-llm 代理）
LOCAL_LLM_BASE_URL = os.environ.get("MET_LOCAL_LLM_BASE_URL", "http://127.0.0.1:18923/v1").strip()
LOCAL_LLM_ADMIN_URL = os.environ.get("MET_LOCAL_LLM_ADMIN_URL", "http://127.0.0.1:18923").strip()
LOCAL_LLM_MODEL = os.environ.get("MET_LOCAL_LLM_MODEL", "").strip()
LOCAL_LLM_ENABLED = os.environ.get("MET_LOCAL_LLM_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")
LOCAL_LLM_CONFIG_FILE = RUNTIME_DIR / "local_llm.json"
TAGS_CATALOG_FILE = DATA_DIR / "public" / "tags.json"
GPU_STATE_FILE = RUNTIME_DIR / "gpu_state.json"

for _d in (RUNTIME_DIR, WAREHOUSE_DIR, ARTIFACT_DIR, REPORT_DIR, UPLOAD_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def ensure_runtime_dirs() -> None:
    for _d in (RUNTIME_DIR, WAREHOUSE_DIR, ARTIFACT_DIR, REPORT_DIR, UPLOAD_DIR):
        _d.mkdir(parents=True, exist_ok=True)


def _read_saved_ai() -> dict[str, str] | None:
    """读取设置页保存的模型配置；文件不存在或损坏时返回 None。"""
    if not AI_CONFIG_FILE.exists():
        return None
    try:
        raw = json.loads(AI_CONFIG_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        return {k: str(raw.get(k) or "").strip() for k in ("base_url", "api_key", "model")}
    except Exception:
        return None


def ai_values() -> dict[str, str]:
    """当前生效的模型配置：设置页保存的配置优先，否则用环境变量/.env。"""
    saved = _read_saved_ai()
    if saved is not None:
        return {**saved, "source": "settings"}
    return {"base_url": AI_BASE_URL, "api_key": AI_API_KEY, "model": AI_MODEL,
            "source": "env" if (AI_BASE_URL or AI_API_KEY or AI_MODEL) else "none"}


def ai_settings() -> dict[str, object]:
    """可安全返回给前端的模型配置摘要（不包含完整密钥）。"""
    values = ai_values()
    configured = bool(values["base_url"] and values["api_key"] and values["model"])
    key = values["api_key"]
    assistant = assistant_settings()
    return {
        "configured": configured,
        "base_url": values["base_url"] or None,
        "model": values["model"] or None,
        "has_key": bool(key),
        "key_hint": (("…" + key[-4:]) if len(key) >= 8 else "…" + key[-2:]) if key else None,
        "source": values["source"],
        "config_file": str(AI_CONFIG_FILE),
        "mode": assistant["mode"],
        "mode_label": assistant["mode_label"],
        "local_strategy": assistant["local_strategy"],
        "local_strategy_label": assistant["local_strategy_label"],
        "local_strategy_desc": assistant["local_strategy_desc"],
        "local_strategies": assistant["local_strategies"],
        "hint": ("在下方填写并保存后立即生效；也可以配置项目根目录或 backend 目录的 .env "
                 "（MET_AI_BASE_URL / MET_AI_API_KEY / MET_AI_MODEL）后重启服务。"
                 "密钥仅保存于本机运行目录，不会回传到页面。"),
    }


def save_ai_config(base_url: str, api_key: str, model: str) -> None:
    """持久化设置页的模型配置（仅本机运行目录）。"""
    data = {"base_url": base_url.strip(), "api_key": api_key.strip(),
            "model": model.strip()}
    AI_CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        AI_CONFIG_FILE.chmod(0o600)
    except OSError:
        pass


def clear_ai_config() -> None:
    """清除设置页配置，回退到环境变量/.env。"""
    try:
        AI_CONFIG_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def _read_assistant_config() -> dict[str, object]:
    """读取助手模型来源配置；文件不存在或损坏时返回空字典。"""
    if not ASSISTANT_CONFIG_FILE.exists():
        return {}
    try:
        raw = json.loads(ASSISTANT_CONFIG_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def assistant_mode() -> str:
    """当前助手模型来源：保存值优先，其次 MET_ASSISTANT_MODE，最后按云端配置推导。"""
    raw = _read_assistant_config()
    saved = str(raw.get("mode") or "").strip().lower()
    if saved in ASSISTANT_MODES:
        return saved
    if ASSISTANT_MODE_ENV in ASSISTANT_MODES:
        return ASSISTANT_MODE_ENV
    values = ai_values()
    return "api" if (values["base_url"] and values["api_key"] and values["model"]) else "local"


def save_assistant_mode(mode: str) -> str:
    """持久化助手模型来源；只改 mode，保留其它助手配置。"""
    mode = str(mode or "").strip().lower()
    if mode not in ASSISTANT_MODES:
        raise ValueError("mode 必须是 local / api / none")
    data = _read_assistant_config()
    data["mode"] = mode
    data.setdefault("local_strategy", DEFAULT_LOCAL_STRATEGY)
    ASSISTANT_CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        ASSISTANT_CONFIG_FILE.chmod(0o600)
    except OSError:
        pass
    return mode


def save_local_strategy(strategy: str) -> str:
    """持久化本地 LLM 基座策略；只改 local_strategy，保留其它助手配置。"""
    strategy = str(strategy or "").strip().lower()
    if strategy not in {s["id"] for s in LOCAL_STRATEGIES}:
        raise ValueError("local_strategy 必须是 fixed_spark_1_7b / hardware_adaptive")
    data = _read_assistant_config()
    data["local_strategy"] = strategy
    ASSISTANT_CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        ASSISTANT_CONFIG_FILE.chmod(0o600)
    except OSError:
        pass
    return strategy


def clear_assistant_mode() -> None:
    """清除手动选择的模型来源，恢复按环境变量 / 云端配置自动推导。"""
    data = _read_assistant_config()
    data.pop("mode", None)
    if data:
        ASSISTANT_CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            ASSISTANT_CONFIG_FILE.chmod(0o600)
        except OSError:
            pass
    else:
        try:
            ASSISTANT_CONFIG_FILE.unlink(missing_ok=True)
        except OSError:
            pass


def assistant_settings() -> dict[str, object]:
    """可安全返回给前端的助手模型来源摘要。"""
    mode = assistant_mode()
    raw = _read_assistant_config()
    strategy = str(raw.get("local_strategy") or DEFAULT_LOCAL_STRATEGY)
    if strategy not in {s["id"] for s in LOCAL_STRATEGIES}:
        strategy = DEFAULT_LOCAL_STRATEGY
    strategy_meta = next(s for s in LOCAL_STRATEGIES if s["id"] == strategy)
    return {
        "mode": mode,
        "mode_label": ASSISTANT_MODE_LABELS[mode],
        "local_strategy": strategy,
        "local_strategy_label": strategy_meta["label"],
        "local_strategy_desc": strategy_meta["desc"],
        "local_strategies": [dict(s) for s in LOCAL_STRATEGIES],
        "config_file": str(ASSISTANT_CONFIG_FILE),
    }


# ---------------- v0.6 本地 LLM 配置 ----------------
def _read_saved_local() -> dict[str, object] | None:
    if not LOCAL_LLM_CONFIG_FILE.exists():
        return None
    try:
        raw = json.loads(LOCAL_LLM_CONFIG_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        return raw
    except Exception:
        return None


def local_llm_values() -> dict[str, object]:
    """当前生效的本地 LLM 配置：设置页保存优先，否则用环境变量/默认值。"""
    raw = _read_saved_local()
    if raw is not None:
        return {
            "enabled": bool(raw.get("enabled", True)),
            "base_url": str(raw.get("base_url") or LOCAL_LLM_BASE_URL).strip().rstrip("/"),
            "admin_url": str(raw.get("admin_url") or LOCAL_LLM_ADMIN_URL).strip().rstrip("/"),
            "model": str(raw.get("model") or "").strip(),
            "source": "settings",
        }
    return {
        "enabled": LOCAL_LLM_ENABLED,
        "base_url": LOCAL_LLM_BASE_URL.rstrip("/"),
        "admin_url": LOCAL_LLM_ADMIN_URL.rstrip("/"),
        "model": LOCAL_LLM_MODEL,
        "source": "env",
    }


def local_llm_settings() -> dict[str, object]:
    v = local_llm_values()
    return {
        "enabled": v["enabled"],
        "base_url": v["base_url"],
        "admin_url": v["admin_url"],
        "model": v["model"] or None,
        "source": v["source"],
        "config_file": str(LOCAL_LLM_CONFIG_FILE),
        "hint": ("本机 OpenAI 兼容服务地址（仅允许回环地址）；默认对接 DSH local-llm 代理 "
                 "http://127.0.0.1:18923/v1，模型名留空时自动发现。私有数据只走这里，不经过云端。"),
    }


def save_local_llm_config(base_url: str, admin_url: str = "", model: str = "", enabled: bool = True) -> None:
    data = {
        "enabled": bool(enabled),
        "base_url": base_url.strip().rstrip("/"),
        "admin_url": admin_url.strip().rstrip("/"),
        "model": model.strip(),
    }
    LOCAL_LLM_CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        LOCAL_LLM_CONFIG_FILE.chmod(0o600)
    except OSError:
        pass


def clear_local_llm_config() -> None:
    try:
        LOCAL_LLM_CONFIG_FILE.unlink(missing_ok=True)
    except OSError:
        pass
