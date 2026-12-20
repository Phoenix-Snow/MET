"""v0.6 本地 LLM 接入与模型路由（离线优先、私有数据不出本机）。

- 本地端点：任何兼容 OpenAI /chat/completions 的回环服务；默认对接 DSH local-llm 代理
  （http://127.0.0.1:18923/v1）。
- 本系统只读探测和调用“已经加载好”的本地模型，绝不主动加载/卸载/启动本机 LLM 插件
  （模型加载与显存释放由用户或外部本地 LLM 插件自行管理），避免与预测模型抢 GPU 冲突；
  未加载或不可达时各业务直接走确定性降级。
- 路由规则：
  * sensitive=True（私有数据）→ 只允许本地模型，绝不回落云端；
  * sensitive=False → 优先本地，本地不可用且云端已配置时回落云端；
  * 任何不可用情况都抛出 LLMUnavailable，由各业务模块走确定性降级（相似度/抽取式/规则）。
- 所有调用记录元数据审计（llm_calls 表），不记录私有正文。
"""
from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import config

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "0:0:0:0:0:0:0:1"}


class LLMUnavailable(RuntimeError):
    """模型不可用（本地/云端）。kind: disabled | unreachable | not_loaded | http | empty | sensitive_blocked。"""

    def __init__(self, message: str, *, kind: str = "error", status: int | None = None, detail: str = ""):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.detail = detail


def is_loopback_url(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return host in _LOOPBACK_HOSTS


def _http_json(method: str, url: str, payload: Any = None, timeout: float = 5.0,
               headers: dict[str, str] | None = None) -> tuple[int, Any]:
    data = None
    hdrs = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw) if raw else {}
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as e:
        try:
            raw = e.read().decode("utf-8", "replace")
            try:
                body = json.loads(raw)
            except Exception:
                body = raw
        except Exception:
            body = ""
        return e.code, body


def _err_text(body: Any, status: int | None = None) -> str:
    if isinstance(body, dict):
        msg = body.get("error")
        if isinstance(msg, dict):
            msg = msg.get("message") or msg.get("code")
        msg = msg or body.get("detail") or body.get("message") or body.get("error")
        if msg:
            return f"HTTP {status}: {str(msg)[:300]}" if status else str(msg)[:300]
    if isinstance(body, str) and body:
        return f"HTTP {status}: {body[:300]}" if status else body[:300]
    return f"HTTP {status}" if status else "请求失败"


# ---------------- 本地服务探针与控制 ----------------
def broker_status(timeout: float = 1.5) -> dict[str, Any]:
    """GET admin/status，返回 {} 表示管理员接口不可达。"""
    v = config.local_llm_values()
    admin = str(v.get("admin_url") or "").rstrip("/")
    if not admin or not is_loopback_url(admin):
        return {}
    try:
        status, body = _http_json("GET", admin + "/admin/status", timeout=timeout)
        return body if status == 200 and isinstance(body, dict) else {}
    except Exception:
        return {}


def local_status(timeout: float = 1.5) -> dict[str, Any]:
    """完整本地 LLM 状态（供 API 与硬件仲裁使用）。"""
    v = config.local_llm_values()
    out: dict[str, Any] = {
        "enabled": bool(v.get("enabled")),
        "base_url": v.get("base_url"),
        "admin_url": v.get("admin_url"),
        "configured_model": v.get("model") or None,
        "model": None,
        "models": [],
        "reachable": False,
        "loaded": False,
        "available": False,
        "state": "disabled",
        "detail": "",
        "purpose": "private_data_only",
        "server": None,
        "gpu": None,
        "load_seconds_estimate": 20.0,
        "unload_seconds_estimate": 3.0,
        "vram_mb_estimate": 4096.0,
    }
    if not out["enabled"]:
        out["detail"] = "本地 LLM 已在配置中停用"
        return out
    base = str(v.get("base_url") or "").rstrip("/")
    if not is_loopback_url(base):
        out["state"] = "blocked"
        out["detail"] = "本地 LLM 只允许回环地址（127.0.0.1/localhost/::1），拒绝非本机地址"
        return out
    # /v1/models
    try:
        status, body = _http_json("GET", base + "/models", timeout=timeout)
        if status == 200 and isinstance(body, dict):
            ids = [str(m.get("id")) for m in (body.get("data") or []) if isinstance(m, dict) and m.get("id")]
            out["models"] = ids
            out["reachable"] = True
    except Exception as e:  # noqa: BLE001
        out["detail"] = f"本地 LLM 端点不可达：{type(e).__name__}"
    # admin/status（DSH local-llm broker 语义）
    st = broker_status(timeout=timeout)
    if st:
        server = st.get("server") if isinstance(st.get("server"), dict) else {}
        gpu = st.get("gpu") if isinstance(st.get("gpu"), dict) else None
        budget = st.get("budget") if isinstance(st.get("budget"), dict) else {}
        out["server"] = {k: server.get(k) for k in ("status", "modelId", "pid", "port", "loadMs", "lastError", "baseUrl")}
        out["gpu"] = ({k: gpu.get(k) for k in ("available", "name", "totalMb", "usedMb", "freeMb", "util")}
                      if isinstance(gpu, dict) else None)
        out["budget"] = budget
        out["decision"] = st.get("decision")
        ctx = server.get("ctx")
        if not isinstance(ctx, (int, float)):
            dec = st.get("decision") if isinstance(st.get("decision"), dict) else {}
            ctx = dec.get("ctx")
        if not isinstance(ctx, (int, float)):
            ctx = budget.get("ctxTotal")
        if isinstance(ctx, (int, float)) and ctx > 0:
            out["context_tokens"] = int(ctx)
        running = str(server.get("status") or "").lower() in ("running", "ready")
        model_id = server.get("modelId")
        if running and model_id:
            out["loaded"] = True
            out["model"] = str(model_id)
        load_ms = server.get("loadMs")
        if isinstance(load_ms, (int, float)) and load_ms > 0:
            out["load_seconds_estimate"] = round(max(3.0, float(load_ms) / 1000.0), 1)
        vram = budget.get("modelBudgetMb") or budget.get("vramBudgetMb")
        if isinstance(vram, (int, float)) and vram > 0:
            out["vram_mb_estimate"] = float(vram)
        elif out["gpu"] and out["gpu"].get("totalMb"):
            # 无预算信息时保守估计：单模型约 40% 显存
            out["vram_mb_estimate"] = float(out["gpu"]["totalMb"]) * 0.4
        out["available"] = bool(running and model_id)
        out["state"] = "ready" if out["available"] else "stopped"
        if not running and server.get("lastError"):
            out["detail"] = str(server.get("lastError"))[:300]
        return out
    # 外部 OpenAI 兼容本地服务（无 broker 管理接口）：只要有模型清单即可用
    if out["reachable"]:
        model = v.get("model") or (out["models"][0] if out["models"] else None)
        out["available"] = bool(model)
        out["loaded"] = bool(out["available"])
        out["model"] = model
        out["state"] = "ready" if out["available"] else "no_model"
        if not model:
            out["detail"] = "本地端点可达但没有可用模型"
    else:
        out["state"] = "unreachable"
        out["detail"] = out["detail"] or "本地 LLM 服务未启动或端口不可达"
    return out


def ensure_loaded(model: str | None = None) -> str:
    """只读检查本地模型是否已加载，返回模型 id；绝不主动加载。

    本系统不启动、不加载、不卸载本机 LLM 插件/模型（由用户或外部插件管理），
    未加载时抛 LLMUnavailable(kind="not_loaded")，由业务层走确定性降级。
    """
    v = config.local_llm_values()
    if not v.get("enabled"):
        raise LLMUnavailable("本地 LLM 已停用", kind="disabled")
    base = str(v.get("base_url") or "").rstrip("/")
    if not is_loopback_url(base):
        raise LLMUnavailable("本地 LLM 只允许回环地址", kind="disabled")
    st = local_status()
    if st.get("state") == "blocked":
        raise LLMUnavailable(str(st.get("detail")), kind="disabled")
    wanted = model or v.get("model") or None
    if st.get("loaded") and st.get("model") and (not wanted or wanted == st.get("model")):
        return str(st["model"])
    if st.get("loaded") and st.get("model"):
        raise LLMUnavailable(f"本地当前加载模型为 {st.get('model')}，与请求的 {wanted} 不一致",
                             kind="not_loaded")
    raise LLMUnavailable(
        "本地模型未加载（本系统不主动启动/加载本机 LLM 插件，请由本地 LLM 插件自行加载；"
        "当前使用算法/抽取式回退）", kind="not_loaded")


def _strategy_models(models: list[str], strategy: str) -> list[tuple[str, float]]:
    """按基座策略从已安装模型里挑候选，返回 (model_id, 预计显存 MB)，优先级从高到低。"""
    picked: list[tuple[str, float]] = []
    for raw in models:
        mid = str(raw or "").strip()
        low = mid.lower().replace("_", "-")
        if not low:
            continue
        if "1.7b" in low or "1-7b" in low:
            picked.append((mid, 3500.0))
        elif "4b" in low and ("iq4" in low or "q5" in low):
            picked.append((mid, 7300.0 if "iq4" in low else 7800.0))
    if strategy == "fixed_spark_1_7b":
        return [p for p in picked if "1.7b" in p[0].lower().replace("_", "-")
                or "1-7b" in p[0].lower().replace("_", "-")]
    return sorted(picked, key=lambda item: item[1], reverse=True)


def apply_local_strategy(strategy: str | None = None, *, timeout: float = 120.0) -> dict[str, Any]:
    """按基座策略请本机本地 LLM 插件加载对应模型（只在用户显式应用时调用）。

    仅支持带管理员接口的本机 broker（如 DSH local-llm）；外部 OpenAI 兼容服务
    没有切换模型接口，会明确拒绝。加载前遵守本系统 GPU 仲裁，避免和预测任务抢卡。
    """
    strategy = str(strategy or config.assistant_settings().get("local_strategy") or "").strip()
    st = local_status(timeout=2.0)
    installed = [str(m) for m in (st.get("models") or []) if m]
    candidates = _strategy_models(installed, strategy)
    if not candidates:
        need = "Spark 1.7B Q4_K_M" if strategy == "fixed_spark_1_7b" else "Spark 1.7B / 4B"
        raise LLMUnavailable(f"本机未安装策略所需的本地模型（{need}）；请先在本地 LLM 插件里安装模型",
                             kind="not_loaded")
    v = config.local_llm_values()
    admin = str(v.get("admin_url") or "").rstrip("/")
    if not admin or not is_loopback_url(admin):
        raise LLMUnavailable("本地 LLM 未提供本机管理员接口，无法自动切换基座；请在本机 LLM 插件中选择模型",
                             kind="disabled")
    chosen = candidates[0][0]
    if strategy == "hardware_adaptive":
        gpu = st.get("gpu") if isinstance(st.get("gpu"), dict) else {}
        free = gpu.get("freeMb")
        if isinstance(free, (int, float)):
            budget = float(free) - 1024.0
            fits = [c for c in candidates if c[1] <= budget]
            chosen = (fits[0] if fits else candidates[-1])[0]
    from . import gpu_arbiter
    try:
        with gpu_arbiter.ARBITER.llm_lease("local.apply_strategy", timeout_s=min(30.0, timeout / 4)):
            status, body = _http_json("POST", admin + "/admin/load", {"model": chosen}, timeout=timeout)
    except TimeoutError as e:
        raise LLMUnavailable(str(e), kind="unreachable") from e
    if status != 200:
        raise LLMUnavailable(f"本机本地 LLM 加载基座失败：{_err_text(body, status)}", kind="http", status=status)
    res = local_status(timeout=2.0)
    return {"strategy": strategy, "model": chosen, "state": res.get("state"), "loaded": res.get("loaded"),
            "detail": res.get("detail") or ""}


# ---------------- 对话调用 ----------------
def _log_call(task: str, backend: str, model: str, sensitive: bool, ok: bool,
              fallback: str = "", latency_ms: int = 0, error: str = "") -> None:
    try:
        from .db import get_conn, utcnow
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO llm_calls(ts,task,backend,model,sensitive,ok,fallback,latency_ms,error) VALUES(?,?,?,?,?,?,?,?,?)",
                (utcnow(), task, backend, model, int(bool(sensitive)), int(bool(ok)), fallback, int(latency_ms), error[:400]),
            )
    except Exception:
        pass


def _messages_json(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    return [{"role": str(m.get("role") or "user"), "content": str(m.get("content") or "")} for m in messages]


def _message_chars(messages: list[dict[str, str]]) -> int:
    """保守估算上下文占用：按字符数计（中文约 1 字/token，英文更宽松）。"""
    return sum(len(str(m.get("content") or "")) for m in messages)


def compress_messages(messages: list[dict[str, str]], context_tokens: int,
                      threshold: float = 0.8) -> tuple[list[dict[str, str]], bool]:
    """硬件自适应策略下的内置压缩工具：上下文达到阈值后压缩较早对话。

    不调用额外模型：保留全部 system 指令与当前轮输入，把较早对话压成短摘要，
    并裁剪超长当前输入，确保总字符数回落到阈值预算内。
    """
    msgs = _messages_json(messages)
    if context_tokens <= 0:
        return msgs, False
    budget = max(512, int(context_tokens * threshold))
    if _message_chars(msgs) <= budget:
        return msgs, False
    target = max(384, int(budget * 0.9))
    systems = [m for m in msgs if m["role"] == "system"]
    dialogue = [m for m in msgs if m["role"] != "system"]
    if not dialogue:
        dialogue = [{"role": "user", "content": " "}]
    current = dialogue[-1]
    earlier = dialogue[:-1]
    system_text = "\n".join(m["content"] for m in systems if m["content"].strip())
    system_budget = max(128, target // 4)
    if len(system_text) > system_budget:
        system_text = system_text[:system_budget] + "…"
    summary_budget = max(160, target // 3)
    if earlier:
        lines = []
        for m in earlier:
            text = " ".join(str(m["content"]).split())
            lines.append(("用户：" if m["role"] == "user" else "助手：") + text[:160])
        summary = "较早对话（已压缩）：\n" + "\n".join(lines)
        if len(summary) > summary_budget:
            summary = summary[:summary_budget] + "…"
    else:
        summary = ""
    used = len(system_text) + len(summary) + 128
    current_budget = max(128, target - used)
    current_text = current["content"]
    if len(current_text) > current_budget:
        current_text = current_text[:current_budget] + "…（输入过长，已按上下文预算压缩）"
    out: list[dict[str, str]] = []
    if system_text:
        out.append({"role": "system", "content": system_text})
    if summary:
        out.append({"role": "system", "content": summary})
    out.append({"role": current["role"], "content": current_text})
    return out, True


def local_chat(messages: list[dict[str, str]], *, model: str | None = None, max_tokens: int = 1024,
               timeout: float = 120.0, temperature: float = 0.2,
               task: str = "chat") -> dict[str, Any]:
    v = config.local_llm_values()
    base = str(v.get("base_url") or "").rstrip("/")
    started = time.perf_counter()
    model_id = ensure_loaded(model)
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    out_msgs = _messages_json(messages)
    context_compressed = False
    strategy = str(config.assistant_settings().get("local_strategy") or "")
    if strategy == "hardware_adaptive":
        st = local_status(timeout=1.0)
        ctx_tokens = int(st.get("context_tokens") or 0) if isinstance(st, dict) else 0
        out_msgs, context_compressed = compress_messages(out_msgs, ctx_tokens, threshold=0.8)
    payload = {"model": model_id, "messages": out_msgs, "temperature": temperature,
               "max_tokens": int(max_tokens), "stream": False}
    # 推理型小模型（如 spark/Qwen3 系）默认会把预算全花在 reasoning_content 上、content 为空；
    # 先尝试关闭思考模板；模板不支持该参数时（400/422）再回退原始请求。
    payload_nothink = {**payload, "chat_template_kwargs": {"enable_thinking": False}}
    try:
        status, body = _http_json("POST", url, payload_nothink, timeout=timeout)
        if status in (400, 422):
            status, body = _http_json("POST", url, payload, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        _log_call(task, "local", model_id, True, False, latency_ms=int((time.perf_counter() - started) * 1000),
                  error=f"{type(e).__name__}: {e}")
        raise LLMUnavailable(f"本地 LLM 调用失败：{type(e).__name__}: {str(e)[:200]}", kind="unreachable") from e
    if status != 200:
        err = _err_text(body, status)
        _log_call(task, "local", model_id, True, False, latency_ms=int((time.perf_counter() - started) * 1000), error=err)
        kind = "not_loaded" if status in (409, 503) else "http"
        raise LLMUnavailable(f"本地 LLM 调用失败：{err}", kind=kind, status=status)
    text = ""
    reasoning = ""
    if isinstance(body, dict):
        choice = (body.get("choices") or [{}])[0] if isinstance(body.get("choices"), list) else {}
        msg = choice.get("message") if isinstance(choice, dict) else {}
        text = str((msg or {}).get("content") or "").strip()
        reasoning = str((msg or {}).get("reasoning_content") or "").strip()
        if not text and isinstance(body.get("content"), list):
            text = "".join(str(b.get("text") or "") for b in body["content"] if isinstance(b, dict)).strip()
        # 模板未关闭思考且思考吃满预算：放大预算重试一次
        if not text and reasoning and str(choice.get("finish_reason") or "") == "length":
            try:
                bigger = min(max(int(max_tokens) * 3, 512), 4096)
                st2, body2 = _http_json("POST", url, {**payload, "max_tokens": bigger,
                                                      "chat_template_kwargs": {"enable_thinking": False}},
                                        timeout=timeout)
                if st2 != 200:
                    st2, body2 = _http_json("POST", url, {**payload, "max_tokens": bigger}, timeout=timeout)
                if st2 == 200 and isinstance(body2, dict):
                    m2 = ((body2.get("choices") or [{}])[0] or {}).get("message") or {}
                    text = (str(m2.get("content") or "").strip()
                            or str(m2.get("reasoning_content") or "").strip())
            except Exception:  # noqa: BLE001
                pass
    if not text:
        _log_call(task, "local", model_id, True, False, latency_ms=int((time.perf_counter() - started) * 1000),
                  error="empty response")
        raise LLMUnavailable("本地 LLM 返回空内容", kind="empty")
    latency = int((time.perf_counter() - started) * 1000)
    _log_call(task, "local", model_id, True, True, latency_ms=latency)
    return {"text": text, "backend": "local", "model": model_id, "protocol": "openai",
            "latency_ms": latency, "task": task, "context_compressed": context_compressed}


def cloud_configured() -> bool:
    v = config.ai_values()
    return bool(v.get("base_url") and v.get("api_key") and v.get("model"))


def cloud_chat(messages: list[dict[str, str]], *, max_tokens: int = 1024, timeout: float = 90.0,
               task: str = "chat", retry_empty: bool = True) -> dict[str, Any]:
    from . import api as api_mod  # 延迟导入，复用协议兼容实现
    values = config.ai_values()
    if not cloud_configured():
        raise LLMUnavailable("云端模型尚未配置", kind="disabled")
    started = time.perf_counter()
    try:
        reply, protocol = api_mod._ai_call(values, _messages_json(messages), max_tokens=max_tokens,
                                           timeout=int(timeout), retry_empty=retry_empty)
    except Exception as e:  # noqa: BLE001
        err = api_mod._ai_error_text(e)
        _log_call(task, "cloud", str(values.get("model") or ""), False, False,
                  latency_ms=int((time.perf_counter() - started) * 1000), error=err)
        raise LLMUnavailable(f"云端模型调用失败：{err}", kind="unreachable") from e
    latency = int((time.perf_counter() - started) * 1000)
    _log_call(task, "cloud", str(values.get("model") or ""), False, True, latency_ms=latency)
    return {"text": reply, "backend": "cloud", "model": str(values.get("model") or ""),
            "protocol": protocol, "latency_ms": latency, "task": task}


def chat(task: str, messages: list[dict[str, str]], *, sensitive: bool = False, allow_cloud: bool = True,
         max_tokens: int = 1024, timeout: float = 120.0, temperature: float = 0.2,
         ) -> dict[str, Any]:
    """统一入口：私有/敏感内容只走本地；公开内容云端优先、本地兜底。

    只调用已加载的本地模型，不主动加载/卸载本机 LLM 插件；不可用时抛 LLMUnavailable，
    调用方走确定性降级。
    """
    def local_call() -> dict[str, Any]:
        # 与预测模型/训练共享 GPU：等待预测占用结束，或超时后降级
        from . import gpu_arbiter
        lease_timeout = min(30.0, max(5.0, timeout / 4))
        with gpu_arbiter.ARBITER.llm_lease(task, timeout_s=lease_timeout):
            return local_chat(messages, max_tokens=max_tokens, timeout=timeout, temperature=temperature,
                              task=task)

    if sensitive:
        if not config.local_llm_values().get("enabled"):
            _log_call(task, "none", "", True, False, fallback="sensitive_local_only",
                      error="本地 LLM 已停用")
            raise LLMUnavailable("私有/受限内容仅允许本地模型处理；本地 LLM 已停用", kind="sensitive_blocked")
        try:
            res = local_call()
            res["sensitive"] = True
            res["fallback"] = ""
            return res
        except LLMUnavailable as e:
            _log_call(task, "none", "", True, False, fallback="sensitive_local_only", error=str(e)[:300])
            raise LLMUnavailable(f"私有/受限内容仅允许本地模型处理；本地模型不可用：{e}",
                                 kind="sensitive_blocked") from e
        except Exception as e:  # noqa: BLE001
            _log_call(task, "none", "", True, False, fallback="sensitive_local_only",
                      error=f"{type(e).__name__}: {str(e)[:200]}")
            raise LLMUnavailable(f"私有/受限内容仅允许本地模型处理；本地模型不可用：{type(e).__name__}: {str(e)[:200]}",
                                 kind="sensitive_blocked") from e

    # 公开内容：云端优先
    cloud_err: LLMUnavailable | None = None
    if allow_cloud and cloud_configured():
        try:
            res = cloud_chat(messages, max_tokens=max_tokens, timeout=timeout, task=task)
            res["sensitive"] = False
            res["fallback"] = "cloud"
            res["local_error"] = ""
            return res
        except LLMUnavailable as e:
            cloud_err = e

    # 公开内容：本地兜底（只调用已加载模型，不主动加载）
    local_err: LLMUnavailable | None = None
    if config.local_llm_values().get("enabled"):
        try:
            res = local_call()
            res["sensitive"] = False
            res["fallback"] = "local_fallback" if cloud_err else "local"
            res["cloud_error"] = str(cloud_err)[:300] if cloud_err else ""
            return res
        except LLMUnavailable as e:
            local_err = e
        except Exception as e:  # noqa: BLE001
            local_err = LLMUnavailable(f"本地 LLM 不可用：{type(e).__name__}: {str(e)[:200]}", kind="unreachable")
    else:
        local_err = LLMUnavailable("本地 LLM 已停用", kind="disabled")

    msg = f"本地模型不可用（{local_err}）" + (f"；云端模型不可用（{cloud_err}）" if cloud_err else "；云端模型未配置")
    _log_call(task, "none", "", False, False, fallback="offline",
              error=msg[:300])
    raise LLMUnavailable(msg, kind="unreachable")


def status_summary() -> dict[str, Any]:
    st = local_status()
    return {
        "local": st,
        "cloud": {"configured": cloud_configured(), "model": (config.ai_values().get("model") or None)},
        "policy": "sensitive=local_only; public=cloud_first_local_fallback; unavailable=deterministic_fallback",
    }


# ---------------- 简易 TCP 探针（离线判断） ----------------
def network_available(host: str = "127.0.0.1", port: int | None = None, timeout: float = 0.5) -> bool:
    """探测本地服务端口是否可连。"""
    try:
        with socket.create_connection((host, int(port or 443)), timeout=timeout):
            return True
    except Exception:
        return False


_health_lock = threading.Lock()
_health_cache: dict[str, Any] = {"ts": 0.0, "value": None}


def cached_status(ttl: float = 3.0) -> dict[str, Any]:
    with _health_lock:
        now = time.time()
        if _health_cache["value"] is not None and now - float(_health_cache["ts"]) < ttl:
            return _health_cache["value"]  # type: ignore[return-value]
    val = local_status()
    with _health_lock:
        _health_cache["ts"] = time.time()
        _health_cache["value"] = val
    return val
