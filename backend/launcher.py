"""启动器：与主服务共用同一个端口（默认 8765），不额外占用端口。

工作方式：
  * 主服务未运行时，启动器（独立 exe 或 python -m backend.launcher）监听主端口，
    提供静态启动页与 /api/system/start、/api/launcher/exit 接口；
  * 点击「启动服务」后，启动器先让出端口，再拉起主服务（backend.app.main）并等待就绪；
    运行期间启动器进程只做托管，不占端口；
  * 主服务退出（页面「退出系统」）或异常退出后，启动器自动重新接管同一端口，
    浏览器会回到启动页，可再次一键启动；
  * 再次双击 exe 时，若已有启动器或主服务在运行，只打开界面，不重复启动。

只依赖 Python 标准库；打包为单文件无控制台 exe 时也只需要标准库。
"""
from __future__ import annotations

import json
import hmac
import hashlib
import os
import secrets
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    from backend import integrity as _integrity
except Exception:  # 源码不完整时仍允许打开启动页并给出可修复提示
    _integrity = None

APP_NAME = "气象数智协作系统"
IS_WINDOWS = os.name == "nt"


def _resolve_base_dir() -> Path:
    env = os.environ.get("MET_APP_ROOT", "").strip()
    if env:
        return Path(env).resolve()
    if getattr(sys, "frozen", False):
        # exe 位于项目根目录；代码目录、数据目录和虚拟环境也都在根目录下的子文件夹中。
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


BASE_DIR = _resolve_base_dir()


def _load_dotenv() -> None:
    """与 backend/app/config.py 一致：读取 .env，但不覆盖已有环境变量。"""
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

HOST = (os.environ.get("MET_HOST", "127.0.0.1").strip() or "127.0.0.1")
LOCAL_HOST = "127.0.0.1" if HOST in ("0.0.0.0", "::") else HOST
PORT = int(os.environ.get("MET_PORT", "8765"))
MAIN_URL = f"http://{LOCAL_HOST}:{PORT}/"
RUNTIME_DIR = Path(os.environ.get("MET_RUNTIME_DIR", str(BASE_DIR / "runtime")))
FRONTEND_DIR = BASE_DIR / "backend" / "frontend"
LOG_FILE = RUNTIME_DIR / "launcher.log"
SERVER_LOG = RUNTIME_DIR / "server.log"
WINDOW_CLOSE_FLAG = RUNTIME_DIR / "window_close.flag"

NO_PYTHON_MSG = (
    "未找到可用的 Python 运行环境。请先运行 scripts\\start.bat（首次会创建 .venv 并安装依赖），"
    "或设置环境变量 MET_PYTHON 指向已安装依赖的 python.exe。"
)

# 运行期共享状态（供 /api/launcher-status 返回）
STATE: dict[str, object] = {"last_error": None}
_STATE_LOCK = threading.Lock()
_LOG_LOCK = threading.Lock()
_PYTHON_LOCK = threading.Lock()
_PYTHON_CACHE: dict[str, object] = {"checked": False, "path": None}
_UI_PYTHON_CACHE: dict[str, object] = {"checked": False, "path": None}


def _log(message: str) -> None:
    try:
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        now = time.time()
        line = f"[{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))}.{int((now % 1) * 1000):03d}] {message}\n"
        with _LOG_LOCK:
            with open(LOG_FILE, "a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:
        pass


def _set_last_error(value: str | None) -> None:
    with _STATE_LOCK:
        STATE["last_error"] = value


def _get_last_error() -> str | None:
    with _STATE_LOCK:
        value = STATE.get("last_error")
    return str(value) if value else None


def _discard_window_close_flag() -> None:
    try:
        WINDOW_CLOSE_FLAG.unlink(missing_ok=True)
    except OSError:
        pass


def _window_close_requested(max_age: float = 15.0) -> bool:
    """桌面窗口关闭时由窗口宿主写入时间戳标记；新鲜才认领，读取后即删除。

    用于让启动器在主服务退出后一并退出，避免窗口关掉后启动器仍留在后台。
    """
    try:
        if not WINDOW_CLOSE_FLAG.is_file():
            return False
        try:
            stamp = float(WINDOW_CLOSE_FLAG.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            stamp = WINDOW_CLOSE_FLAG.stat().st_mtime
    except OSError:
        return False
    _discard_window_close_flag()
    return abs(time.time() - stamp) <= max_age


# ---------------- 与主服务/启动器的探测 ----------------
def _http_get_json(path: str, timeout: float = 0.8) -> tuple[int | None, dict | None]:
    url = MAIN_URL.rstrip("/") + "/" + path.lstrip("/")
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 (仅本机)
            raw = resp.read()
            data = json.loads(raw.decode("utf-8", errors="replace")) if raw else None
            return resp.status, data if isinstance(data, dict) else None
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read()
            data = json.loads(raw.decode("utf-8", errors="replace")) if raw else None
            return exc.code, data if isinstance(data, dict) else None
        except Exception:
            return exc.code, None
    except Exception:
        return None, None


def _main_running() -> bool:
    status, data = _http_get_json("api/health")
    return bool(data and data.get("service") == "met-multiagent")


def _launcher_running() -> bool:
    status, data = _http_get_json("api/launcher-status")
    return bool(data and data.get("mode") == "launcher")


def _wait_for_service(timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _main_running() or _launcher_running():
            return True
        time.sleep(0.2)
    return False


# ---------------- 主服务的 Python 解释器 ----------------
def _python_candidates() -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()

    def add(value: str | None) -> None:
        if not value:
            return
        key = os.path.normcase(os.path.abspath(value))
        if key in seen:
            return
        seen.add(key)
        candidates.append(value)

    add(os.environ.get("MET_PYTHON", "").strip() or None)
    if IS_WINDOWS:
        add(str(BASE_DIR / "python" / "python.exe"))
        add(str(BASE_DIR / ".venv" / "Scripts" / "python.exe"))
    else:
        add(str(BASE_DIR / "python" / "bin" / "python3"))
        add(str(BASE_DIR / ".venv" / "bin" / "python3"))
        add(str(BASE_DIR / ".venv" / "bin" / "python"))
    if not getattr(sys, "frozen", False):
        add(sys.executable)
    add(shutil.which("python"))
    if not IS_WINDOWS:
        add(shutil.which("python3"))
    return candidates


def _python_has_deps(python: str) -> bool:
    flags = 0
    if IS_WINDOWS:
        flags = subprocess_flags()
    try:
        proc = __import__("subprocess").run(
            [python, "-c", "import fastapi, uvicorn"],
            cwd=str(BASE_DIR),
            stdin=__import__("subprocess").DEVNULL,
            stdout=__import__("subprocess").DEVNULL,
            stderr=__import__("subprocess").DEVNULL,
            timeout=20,
            creationflags=flags,
        )
        return proc.returncode == 0
    except Exception:
        return False


def subprocess_flags() -> int:
    flags = 0
    if IS_WINDOWS:
        flags = getattr(__import__("subprocess"), "CREATE_NO_WINDOW", 0)
        flags |= getattr(__import__("subprocess"), "CREATE_NEW_PROCESS_GROUP", 0)
    return flags


def _find_python() -> str | None:
    """返回第一个能 import fastapi/uvicorn 的 Python；结果缓存。"""
    started = time.perf_counter()
    with _PYTHON_LOCK:
        if _PYTHON_CACHE["checked"]:
            return _PYTHON_CACHE["path"]  # type: ignore[return-value]
        found: str | None = None
        for candidate in _python_candidates():
            if not os.path.isfile(candidate):
                continue
            if _python_has_deps(candidate):
                found = candidate
                break
        _PYTHON_CACHE["checked"] = True
        _PYTHON_CACHE["path"] = found
        _log(
            f"python interpreter for main service: {found or 'NOT FOUND'} "
            f"probe_elapsed_ms={(time.perf_counter() - started) * 1000:.0f}"
        )
        return found


def _python_has_ui_deps(python: str) -> bool:
    import subprocess

    try:
        proc = subprocess.run(
            [python, "-c", "import webview"],
            cwd=str(BASE_DIR),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
            creationflags=subprocess_flags(),
        )
        return proc.returncode == 0
    except Exception:
        return False


def _find_ui_python() -> str | None:
    """返回装有 pywebview 的 Python（桌面窗口宿主用）。"""
    with _PYTHON_LOCK:
        if _UI_PYTHON_CACHE["checked"]:
            return _UI_PYTHON_CACHE["path"]  # type: ignore[return-value]
        found: str | None = None
        for candidate in _python_candidates():
            if not os.path.isfile(candidate):
                continue
            if _python_has_ui_deps(candidate):
                found = candidate
                break
        _UI_PYTHON_CACHE["checked"] = True
        _UI_PYTHON_CACHE["path"] = found
        _log(f"python interpreter for desktop window: {found or 'NOT FOUND'}")
        return found


def _spawn_main():
    """启动 backend.app.main 子进程（无控制台窗口），返回 Popen。"""
    import subprocess

    python = _find_python()
    if not python:
        raise RuntimeError(NO_PYTHON_MSG)
    env = os.environ.copy()
    env["MET_LAUNCHER_SUPERVISED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    log = open(SERVER_LOG, "a", encoding="utf-8")
    flags = 0
    if IS_WINDOWS:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    try:
        return subprocess.Popen(
            [python, "-X", "utf8", "-m", "backend.app.main"],
            cwd=str(BASE_DIR),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=flags,
            close_fds=True,
        )
    finally:
        log.close()


def _log_tail(limit: int = 600) -> str:
    try:
        text = SERVER_LOG.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    text = text.strip()
    if not text:
        return ""
    return text[-limit:].strip().splitlines()[-1]


def _run_main_session() -> str | None:
    """启动主服务并等待其退出。返回启动失败原因（成功托管到退出则返回 None）。"""
    started = time.perf_counter()
    _set_last_error(None)
    try:
        proc = _spawn_main()
    except Exception as exc:  # noqa: BLE001
        message = f"无法启动主服务：{exc}"
        _log(message)
        return message
    _log(f"main service started pid={proc.pid}")
    deadline = time.time() + 90.0
    healthy = False
    while time.time() < deadline:
        code = proc.poll()
        if code is not None:
            break
        if _main_running():
            healthy = True
            break
        time.sleep(0.3)
    if not healthy:
        code = proc.poll()
        if code is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            detail = "主服务启动超时"
        else:
            detail = f"主服务进程已退出（退出码 {code}）"
        tail = _log_tail()
        if tail:
            detail += "：" + tail
        _log("main service failed to start: " + detail)
        return detail
    _log(f"main service healthy pid={proc.pid} startup_elapsed_ms={(time.perf_counter() - started) * 1000:.0f}")
    proc.wait()
    _log(f"main service exited code={proc.returncode}")
    return None


# ---------------- 浏览器 ----------------
def _chromium_app_exe(prefer: str) -> str | None:
    paths: list[str] = []
    if prefer in ("auto", "app", "edge"):
        paths += [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ]
    if prefer in ("auto", "app", "chrome"):
        paths += [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
        ]
    for path in paths:
        if path and os.path.isfile(path):
            return path
    return None


def _reveal_desktop_window() -> bool:
    """已有桌面窗口宿主时，通知它把窗口还原并置前。"""
    if not IS_WINDOWS:
        return False
    try:
        import ctypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenEventW.restype = ctypes.c_void_p
        k32.OpenEventW.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_wchar_p]
        k32.SetEvent.restype = ctypes.c_bool
        k32.SetEvent.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        event_name = f"Local\\MetMultiAgentWindowEvent-port{PORT}"
        for _ in range(6):
            handle = k32.OpenEventW(0x0002, False, event_name)  # EVENT_MODIFY_STATE
            if handle:
                try:
                    k32.SetEvent(handle)
                finally:
                    k32.CloseHandle(handle)
                return True
            time.sleep(0.05)
    except Exception as exc:  # noqa: BLE001
        _log(f"reveal desktop window failed: {exc}")
    return False


def _spawn_desktop_host(ui_url: str) -> bool:
    """用 pythonw 拉起无边框桌面窗口宿主（backend.desktop）。"""
    import subprocess

    python = _find_ui_python()
    if not python:
        return False
    exe = python
    if IS_WINDOWS:
        pythonw = Path(python).with_name("pythonw.exe")
        if pythonw.is_file():
            exe = str(pythonw)
    env = os.environ.copy()
    env["MET_APP_ROOT"] = str(BASE_DIR)
    env["MET_RUNTIME_DIR"] = str(RUNTIME_DIR)
    env["MET_PORT"] = str(PORT)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if IS_WINDOWS else 0
    try:
        with open(RUNTIME_DIR / "window.log", "a", encoding="utf-8") as log:
            subprocess.Popen(
                [exe, "-X", "utf8", "-m", "backend.desktop", "--url", ui_url],
                cwd=str(BASE_DIR),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=flags,
                close_fds=True,
            )
        _log(f"desktop window host spawned: {exe}")
        return True
    except Exception as exc:  # noqa: BLE001
        _log(f"desktop window host failed: {exc}")
        return False


def _open_ui() -> None:
    """打开启动页/主页：优先用桌面窗口宿主，回退到 Edge/Chrome app 窗口或默认浏览器。"""
    mode = (os.environ.get("MET_LAUNCHER_BROWSER", "auto") or "auto").strip().lower()
    if mode in ("none", "0", "off", "false"):
        return
    ui_url = f"{MAIN_URL}?t={int(time.time() * 1000)}"
    if mode in ("auto", "desktop", "webview", "app", "edge", "chrome"):
        if _reveal_desktop_window():
            _log("revealed existing desktop window")
            return
        if _spawn_desktop_host(ui_url):
            _log("opened UI with desktop window")
            return
    if mode in ("auto", "app", "edge", "chrome"):
        exe = _chromium_app_exe(mode)
        if exe:
            try:
                import subprocess

                flags = 0
                if IS_WINDOWS:
                    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                subprocess.Popen(
                    [exe, f"--app={ui_url}", "--window-size=1180,820"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    close_fds=True,
                )
                _log(f"opened UI with app window: {exe}")
                return
            except Exception as exc:  # noqa: BLE001
                _log(f"app window failed ({exc}), fallback to default browser")
    try:
        webbrowser.open(ui_url)
        _log("opened UI with default browser")
    except Exception as exc:  # noqa: BLE001
        _log(f"open browser failed: {exc}")


def _fatal(message: str, show_dialog: bool = True) -> None:
    _log("FATAL: " + message.replace("\n", " | "))
    if show_dialog and IS_WINDOWS:
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)
        except Exception:
            pass
    else:
        try:
            sys.stderr.write(message + "\n")
        except Exception:
            pass


# ---------------- 单实例（按端口区分，避免同机多端口测试互相影响） ----------------
_MUTEX_HANDLE = None


def _acquire_single_instance() -> bool:
    global _MUTEX_HANDLE
    if not IS_WINDOWS:
        return True
    try:
        import ctypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k32.CreateMutexW(None, False, f"Local\\MetMultiAgentLauncher-port{PORT}")
        if not handle:
            return True
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            k32.CloseHandle(handle)
            return False
        _MUTEX_HANDLE = handle
        return True
    except Exception:
        return True


# ---------------- 启动页 HTTP 服务（与主服务同端口） ----------------
_FALLBACK_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><title>气象数智协作系统 · 启动</title>
<style>body{background:#07111e;color:#e7f1fb;font-family:"Microsoft YaHei",sans-serif;display:grid;place-items:center;height:100vh;margin:0}
.card{padding:36px 40px;border:1px solid rgba(98,154,204,.3);border-radius:18px;text-align:center;background:rgba(12,30,51,.92)}
button{margin-top:18px;padding:12px 28px;border:none;border-radius:10px;background:#3ec6ff;font-weight:700;cursor:pointer}</style></head>
<body><main class="card" data-launcher-page="1"><h1>服务已停止</h1>
<p id="msg">启动页资源缺失，仍可一键启动服务。</p>
<button id="start-btn" type="button">启动服务</button></main>
<script>
(function(){var b=document.getElementById('start-btn'),m=document.getElementById('msg');
b.onclick=function(){b.disabled=true;m.textContent='正在启动本机服务，请稍候…';
fetch('/api/system/start',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}).then(function(r){return r.json()}).then(function(d){
if(!d.ok)throw new Error(d.detail||'启动失败');var n=0;var t=setInterval(function(){fetch('/api/health',{cache:'no-store'}).then(function(r){if(r.ok){clearInterval(t);location.reload();}}).catch(function(){})
if(++n>200){clearInterval(t);b.disabled=false;m.textContent='启动超时，请查看 runtime/server.log';}},400);}).catch(function(e){
b.disabled=false;m.textContent='启动失败：'+e.message;});};})();
</script></body></html>"""


def _launcher_html() -> bytes:
    try:
        return (FRONTEND_DIR / "launcher.html").read_bytes()
    except Exception:
        return _FALLBACK_HTML.encode("utf-8")


def _favicon() -> tuple[bytes, str] | None:
    for name, ctype in (("logo.ico", "image/x-icon"), ("logo.png", "image/png")):
        path = FRONTEND_DIR / name
        if path.is_file():
            try:
                return path.read_bytes(), ctype
            except Exception:
                return None
    return None


DEFAULT_CERTIFICATE_TTL = 300.0


def _certificate_ttl() -> float:
    """主页自检通过后启动凭证的有效期；测试可用环境变量缩短。"""
    raw = os.environ.get("MET_LAUNCH_CERT_TTL_SECONDS", "")
    try:
        return max(0.05, float(raw)) if raw.strip() else DEFAULT_CERTIFICATE_TTL
    except (TypeError, ValueError):
        return DEFAULT_CERTIFICATE_TTL


PERSISTED_CREDENTIAL_MAGIC = b"METLC1\n"
PERSISTED_CREDENTIAL_VERSION = 1
_CREDENTIAL_ENTROPY = b"MET-LAUNCHER-CREDENTIAL-v1"


def _credential_path() -> Path:
    """本地加密保存的自检凭证文件；默认在 runtime/integrity（不进入系统备份）。"""
    override = os.environ.get("MET_LAUNCHER_CREDENTIAL_FILE", "").strip()
    if override:
        return Path(override)
    return RUNTIME_DIR / "integrity" / "launcher_credential.bin"


def _root_fingerprint() -> str:
    return hashlib.sha256(str(BASE_DIR.resolve()).lower().encode("utf-8")).hexdigest()[:32]


def _installation_build_id() -> str | None:
    """当前恢复清单的 build_id；修复/升级后旧凭证自动失效。"""
    loader = getattr(_integrity, "load_manifest", None)
    if loader is None:
        return None
    try:
        manifest = loader(BASE_DIR)
    except Exception:
        return None
    value = manifest.get("build_id") if isinstance(manifest, dict) else None
    return str(value) if value else None


def _dpapi_call(protect: bool, data: bytes) -> bytes | None:
    """Windows DPAPI 当前用户级加密（内置完整性校验），失败返回 None。"""
    if not IS_WINDOWS:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class _DataBlob(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char)),
            ]

        def _make_blob(raw: bytes):
            buffer = ctypes.create_string_buffer(raw, max(1, len(raw)))
            blob = _DataBlob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
            return blob, buffer

        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        input_blob, _input_buffer = _make_blob(data)
        entropy_blob, _entropy_buffer = _make_blob(_CREDENTIAL_ENTROPY)
        output_blob = _DataBlob()
        if protect:
            crypt32.CryptProtectData.argtypes = [
                ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.POINTER(_DataBlob),
                ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
            ]
            crypt32.CryptProtectData.restype = wintypes.BOOL
            ok = crypt32.CryptProtectData(
                ctypes.byref(input_blob), None, ctypes.byref(entropy_blob),
                None, None, 0, ctypes.byref(output_blob),
            )
        else:
            crypt32.CryptUnprotectData.argtypes = [
                ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.POINTER(_DataBlob),
                ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
            ]
            crypt32.CryptUnprotectData.restype = wintypes.BOOL
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(input_blob), None, ctypes.byref(entropy_blob),
                None, None, 0, ctypes.byref(output_blob),
            )
        if not ok:
            return None
        try:
            return ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            kernel32.LocalFree(output_blob.pbData)
    except Exception:
        return None


def _credential_fallback_key(create: bool) -> bytes | None:
    """非 Windows 或 DPAPI 不可用时的回退密钥（仅本机可读的随机 256 位文件）。"""
    path = _credential_path()
    key_path = path.with_name(path.name + ".key")
    try:
        if key_path.is_file():
            key = key_path.read_bytes()
            return key if len(key) == 32 else None
        if not create:
            return None
        key_path.parent.mkdir(parents=True, exist_ok=True)
        key = secrets.token_bytes(32)
        tmp = key_path.with_name(f".{key_path.name}.{os.getpid()}.tmp")
        tmp.write_bytes(key)
        os.replace(tmp, key_path)
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        return key
    except OSError:
        return None


def _credential_keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    blocks = bytearray()
    counter = 0
    while len(blocks) < length:
        blocks += hmac.new(key, nonce + counter.to_bytes(4, "big"), "sha256").digest()
        counter += 1
    return bytes(blocks[:length])


def _xor_bytes(left: bytes, right: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(left, right))


def _seal_credential(plain: bytes) -> bytes | None:
    protected = _dpapi_call(True, plain)
    if protected is not None:
        return b"DPAPI1" + protected
    key = _credential_fallback_key(True)
    if key is None:
        return None
    nonce = secrets.token_bytes(16)
    cipher = _xor_bytes(plain, _credential_keystream(key, nonce, len(plain)))
    tag = hmac.new(key, b"met-launcher-credential" + nonce + cipher, "sha256").digest()
    return b"HMAC1" + nonce + tag + cipher


def _unseal_credential(blob: bytes) -> bytes | None:
    if blob.startswith(b"DPAPI1"):
        return _dpapi_call(False, blob[6:])
    if not blob.startswith(b"HMAC1") or len(blob) < 5 + 16 + 32:
        return None
    key = _credential_fallback_key(False)
    if key is None:
        return None
    nonce = blob[5:21]
    tag = blob[21:53]
    cipher = blob[53:]
    expected = hmac.new(key, b"met-launcher-credential" + nonce + cipher, "sha256").digest()
    if not hmac.compare_digest(tag, expected):
        return None
    return _xor_bytes(cipher, _credential_keystream(key, nonce, len(cipher)))


def _save_persisted_credential(issued_at: float, expires_at: float, ttl_seconds: float) -> bool:
    """把本次自检通过的时间与到期时间加密写盘（原子替换）。"""
    record = {
        "v": PERSISTED_CREDENTIAL_VERSION,
        "issued_at": float(issued_at),
        "expires_at": float(expires_at),
        "ttl_seconds": float(ttl_seconds),
        "build_id": _installation_build_id(),
        "root": _root_fingerprint(),
    }
    blob = _seal_credential(json.dumps(record, ensure_ascii=False).encode("utf-8"))
    if blob is None:
        return False
    path = _credential_path()
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "wb") as fh:
            fh.write(PERSISTED_CREDENTIAL_MAGIC + blob)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def _clear_persisted_credential() -> None:
    try:
        _credential_path().unlink(missing_ok=True)
    except OSError:
        pass


def _load_persisted_credential(ttl_seconds: float, *, now: float | None = None) -> dict | None:
    """读取加密保存的启动凭证时间；被篡改、解密失败、绑定不符或过期都返回 None。"""
    path = _credential_path()
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    magic_len = len(PERSISTED_CREDENTIAL_MAGIC)
    if not raw.startswith(PERSISTED_CREDENTIAL_MAGIC) or len(raw) <= magic_len + 5:
        return None
    plain = _unseal_credential(raw[magic_len:])
    if plain is None:
        return None
    try:
        record = json.loads(plain.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(record, dict) or record.get("v") != PERSISTED_CREDENTIAL_VERSION:
        return None
    try:
        issued_at = float(record["issued_at"])
        expires_at = float(record["expires_at"])
        stored_ttl = float(record["ttl_seconds"])
    except (KeyError, TypeError, ValueError):
        return None
    if stored_ttl <= 0 or not (issued_at <= expires_at <= issued_at + stored_ttl + 1.0):
        return None
    if record.get("root") != _root_fingerprint():
        return None
    if record.get("build_id") != _installation_build_id():
        return None
    current = time.time() if now is None else float(now)
    effective_expires = min(expires_at, issued_at + float(ttl_seconds))
    if effective_expires <= current + 0.05:
        return None
    return {
        "issued_at": issued_at,
        "expires_at": effective_expires,
        "ttl_seconds": float(ttl_seconds),
        "remaining": effective_expires - current,
    }


class LaunchCertificate:
    """主页自检通过后签发的一次性限时启动凭证（HMAC + 服务端留底）。

    凭证只在当前启动器进程内有效；使用、重检或退出都会作废，不写盘、
    不能跨进程重放。主页自检完成后 TTL 内主服务退出回到启动页时，启动器
    沿用同一进程内的自检结果并重新签发一枚一次性凭证，无需再次全量自检。
    """

    PREFIX = "met-launch-v1"

    def __init__(
        self,
        ttl_seconds: float = DEFAULT_CERTIFICATE_TTL,
        *,
        clock=time.time,
        secret: bytes | None = None,
    ) -> None:
        self.ttl_seconds = float(ttl_seconds)
        self._clock = clock
        self._secret = secret or secrets.token_bytes(32)
        self._lock = threading.Lock()
        self._token: str | None = None
        self._expires_at = 0.0

    def _valid_locked(self, token: str | None, now: float) -> bool:
        return bool(
            token
            and self._token
            and hmac.compare_digest(token, self._token)
            and now < self._expires_at
        )

    def now(self) -> float:
        """当前时间（与凭证有效期使用同一时钟，便于测试注入）。"""
        return float(self._clock())

    def issue(self, expires_at: float | None = None) -> str:
        with self._lock:
            deadline = (
                float(self._clock()) + self.ttl_seconds
                if expires_at is None
                else float(expires_at)
            )
            nonce = secrets.token_urlsafe(18)
            payload = f"{self.PREFIX}\n{deadline:.6f}\n{nonce}".encode("utf-8")
            signature = hmac.new(self._secret, payload, "sha256").hexdigest()
            self._token = f"v1.{deadline:.6f}.{nonce}.{signature}"
            self._expires_at = deadline
            return self._token

    def validate(self, token: str | None) -> bool:
        with self._lock:
            return self._valid_locked(token, float(self._clock()))

    def consume(self, token: str | None) -> bool:
        """校验并立即消费；同一凭证不能用于第二次启动。"""
        with self._lock:
            if not self._valid_locked(token, float(self._clock())):
                return False
            self._token = None
            self._expires_at = 0.0
            return True

    def revoke(self) -> None:
        with self._lock:
            self._token = None
            self._expires_at = 0.0

    def status(self) -> dict:
        with self._lock:
            now = float(self._clock())
            valid = self._valid_locked(self._token, now)
            if self._token and not valid:
                # 过期后不再向页面暴露旧凭证；点击时会重新自检。
                self._token = None
                self._expires_at = 0.0
            return {
                "available": valid,
                "token": self._token if valid else None,
                "expires_at": self._expires_at if valid else None,
                "ttl_seconds": self.ttl_seconds,
            }


class LauncherHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr):
        super().__init__(addr, Handler)
        self.action: str | None = None
        self.starting = False
        self.start_pending = False
        self._stop_scheduled = False
        self.lock = threading.RLock()
        self.certificate = LaunchCertificate(_certificate_ttl())
        self.checking = False
        self.main_check_reason: str | None = None
        self._main_check_thread: threading.Thread | None = None
        self.full_check_at: float | None = None
        self.full_check_report: dict | None = None
        self.page_ready = threading.Event()
        self.page_state = {
            "state": "checking",
            "ok": False,
            "message": "正在自检启动页必需文件…",
            "restored": [],
            "checked": 0,
        }
        self.repair_state = {
            "state": "waiting",
            "ok": False,
            "message": "尚未执行完整自检（可选）…",
            "restored": [],
            "pending": [],
            "failed": [],
        }
        self.self_replace_pending = None

    def schedule_main_check(self, reason: str) -> bool:
        """在独立线程执行完整的主页自检/修复；HTTP 线程继续服务启动页。"""
        with self.lock:
            if self.checking or self.action == "exit":
                return False
            self.checking = True
            self.main_check_reason = reason
            self.certificate.revoke()
            self.repair_state = {
                "state": "checking",
                "ok": False,
                "message": "正在运行完整自检（校验并修复系统文件、探测运行环境），请稍候…",
                "restored": [],
                "pending": [],
                "failed": [],
                "reason": reason,
            }
            worker = threading.Thread(
                target=_run_selfcheck,
                args=(self, reason),
                name="met-main-selfcheck",
                daemon=True,
            )
            self._main_check_thread = worker
        worker.start()
        return True

    def request_stop(self, action: str) -> None:
        with self.lock:
            if self._stop_scheduled:
                return
            self._stop_scheduled = True
            self.action = action
            if action == "start":
                self.starting = True
            else:
                self.start_pending = False
        threading.Thread(target=self._delayed_shutdown, daemon=True).start()

    def _delayed_shutdown(self) -> None:
        time.sleep(0.08)
        try:
            self.shutdown()
        except Exception:
            pass


class Handler(BaseHTTPRequestHandler):
    server_version = "MetLauncher/2.0"
    protocol_version = "HTTP/1.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_bytes(self, status: int, body: bytes, ctype: str) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
        except Exception:
            pass

    def _send_json(self, status: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _read_json_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(min(length, 16384)) if length > 0 else b""
            value = json.loads(raw.decode("utf-8")) if raw else {}
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html", "/launcher.html"):
            self._send_bytes(200, _launcher_html(), "text/html; charset=utf-8")
        elif path == "/api/launcher-status":
            with self.server.lock:
                repair = dict(self.server.repair_state)
                page = dict(self.server.page_state)
                starting = bool(self.server.starting)
                start_pending = bool(self.server.start_pending)
                checking = bool(self.server.checking)
                check_reason = self.server.main_check_reason
            certificate = self.server.certificate.status()
            self._send_json(200, {
                "ok": True,
                "mode": "launcher",
                "main_running": False,
                "starting": starting,
                "start_pending": start_pending,
                "main_checking": checking,
                "main_check_reason": check_reason,
                "url": MAIN_URL,
                "port": PORT,
                "python": _find_python(),
                "last_error": _get_last_error(),
                "repair": repair,
                "page": page,
                "launch_certificate": certificate,
            })
        elif path == "/api/health":
            # 启动器不是主服务：返回 503，前端据此继续等待主服务就绪
            self._send_json(503, {"ok": False, "service": "met-launcher", "mode": "launcher"})
        elif path == "/favicon.ico":
            icon = _favicon()
            if icon:
                self._send_bytes(200, icon[0], icon[1])
            else:
                self._send_bytes(204, b"", "image/x-icon")
        elif path in ("/static/titlebar.css", "/static/titlebar.js"):
            name = path.rsplit("/", 1)[-1]
            asset = FRONTEND_DIR / name
            if asset.is_file():
                ctype = "text/css; charset=utf-8" if name.endswith(".css") else "application/javascript; charset=utf-8"
                self._send_bytes(200, asset.read_bytes(), ctype)
            else:
                self._send_json(404, {"ok": False, "detail": "not found"})
        else:
            self._send_json(404, {"ok": False, "detail": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        body = self._read_json_body()
        if path in ("/api/system/start", "/api/launcher/start"):
            token = body.get("certificate")
            if not isinstance(token, str):
                token = None
            # 完整自检是可选的：只有用户明确勾选「启动前运行完整自检」（selfcheck=true）
            # 才执行/等待完整自检；不勾选则跳过耗时的全量校验，直接启动主服务。
            # 启动页自身必需文件自检未通过、或上次完整自检发现未修复的问题时，
            # 仍强制走完整自检（修复后再启动），避免带着已知损坏启动。
            want_selfcheck = body.get("selfcheck") is True
            restart_reason: str | None = None
            direct = False
            direct_skip = False
            queued = False
            marked_starting = False
            with self.server.lock:
                blocked = self.server.action == "exit"
                already = bool(self.server.starting or self.server.action == "start")
                if not blocked and not already:
                    if not want_selfcheck and (
                        self.server.page_state.get("state") != "ready"
                        or self.server.repair_state.get("state") == "degraded"
                    ):
                        want_selfcheck = True
                    ready = self.server.repair_state.get("state") == "ready"
                    if not want_selfcheck:
                        # 未勾选自检：跳过完整自检，立即启动主服务。
                        direct_skip = True
                        marked_starting = True
                        self.server.certificate.revoke()
                        self.server.start_pending = False
                        self.server.starting = True
                    elif ready and self.server.certificate.consume(token):
                        # 自检在点击前已完成：凭有效且未使用的限时凭证直接启动。
                        direct = True
                        marked_starting = True
                        self.server.start_pending = False
                        self.server.starting = True
                    else:
                        # 勾选了自检但尚无有效凭证：点击请求排队，自检线程不中断；
                        # 完成后自动启动。已过期/被拒绝的凭证或上次启动/自检失败：
                        # 强制重新完整自检与修复。
                        if not self.server.checking:
                            if ready:
                                restart_reason = "certificate_expired_or_invalid"
                            elif self.server.repair_state.get("state") == "degraded":
                                restart_reason = "retry_after_check_failure"
                            else:
                                restart_reason = "requested"
                        self.server.certificate.revoke()
                        self.server.starting = True
                        self.server.start_pending = True
                        marked_starting = True
                        queued = True
            if blocked:
                self._send_json(409, {"ok": False, "detail": "启动器正在退出"})
                return
            if already:
                self._send_json(200, {"ok": True, "starting": True, "url": MAIN_URL})
                return
            if not _find_python():
                if marked_starting:
                    with self.server.lock:
                        self.server.start_pending = False
                        self.server.starting = False
                self._send_json(500, {"ok": False, "detail": NO_PYTHON_MSG})
                return
            _set_last_error(None)
            if direct_skip:
                _log("start accepted mode=skip (full selfcheck skipped by user)")
                self._send_json(200, {
                    "ok": True, "starting": True, "accepted": "skipped", "url": MAIN_URL,
                })
                self.server.request_stop("start")
                return
            if direct:
                _log("start accepted mode=certificate (valid time-limited credential)")
                self._send_json(200, {
                    "ok": True, "starting": True, "accepted": "certificate", "url": MAIN_URL,
                })
                self.server.request_stop("start")
                return
            # 不在此处等待或打断自检线程：立即返回，由完成后自动开始端口交接。
            if restart_reason:
                _log(f"start queued; scheduling fresh main selfcheck reason={restart_reason}")
                self.server.schedule_main_check(restart_reason)
                detail = "已收到启动请求；正在自检并准备启动，通过后自动进入主页。"
            else:
                _log("start queued while main selfcheck is still running")
                detail = "已收到启动请求；主页自检仍在进行，完成后会自动进入主页。"
            self._send_json(202, {
                "ok": True,
                "starting": True,
                "queued": True,
                "detail": detail,
                "url": MAIN_URL,
            })
            return
        elif path == "/api/launcher/exit":
            with self.server.lock:
                if self.server.starting:
                    self._send_json(409, {"ok": False, "detail": "正在启动服务，无法退出启动器"})
                    return
                blocked = self.server.action is not None
            if blocked:
                self._send_json(200, {"ok": True, "exiting": True})
                return
            self._send_json(200, {"ok": True, "exiting": True})
            self.server.request_stop("exit")
        else:
            self._send_json(404, {"ok": False, "detail": "not found"})


def _bind_launcher(retry_seconds: float) -> LauncherHTTPServer:
    deadline = time.time() + max(0.0, retry_seconds)
    last_exc: OSError | None = None
    while True:
        try:
            return LauncherHTTPServer((HOST, PORT))
        except OSError as exc:
            last_exc = exc
            if time.time() >= deadline:
                raise
            time.sleep(0.15)
    raise last_exc  # pragma: no cover


def _run_boot_check(server: LauncherHTTPServer) -> bool:
    """第一层：只检查启动页自身，通过即允许显示窗口；整个阶段不扫描依赖环境。"""
    started = time.perf_counter()
    if _integrity is None:
        with server.lock:
            server.page_state = {
                "state": "degraded",
                "ok": False,
                "message": "自检组件不可用；启动页无法完成必需的自检。",
                "restored": [],
                "checked": 0,
            }
        server.page_ready.set()
        _log("bootcheck state=degraded elapsed_ms=0 integrity_module_unavailable")
        return False
    restored: list = []
    try:
        report = _integrity.verify_boot_files(BASE_DIR)
        if not report.get("ok"):
            # 只有启动页自身缺失/损坏时才在这里恢复系统文件；不读整个 payload。
            _log(
                "bootcheck needs repair: "
                + ",".join(str(item.get("path", "")) for item in report.get("problems", []))
            )
            repaired = _integrity.repair_installation(BASE_DIR)
            restored = list(repaired.get("restored", []))
            frozen = bool(getattr(sys, "frozen", False))
            exe_name = Path(sys.executable).name
            for item in repaired.get("pending", []):
                staged = item.get("staged")
                if frozen and str(item.get("path", "")) == exe_name and staged:
                    server.self_replace_pending = Path(staged)
            # repair_installation 的正常结果也可能因为外部占用未能恢复启动页文件。
            report = _integrity.verify_boot_files(BASE_DIR)
        ok = bool(report.get("ok")) and not report.get("source_error")
        if report.get("source_error"):
            message = f"启动页必需文件无法自检：{report['source_error']}；请用启动器修复。"
            state = "degraded"
        elif ok:
            state = "ready"
            message = (
                f"启动页自检通过，已自动修复 {len(restored)} 项，正在显示启动页。"
                if restored
                else "启动页所需文件完整，已可显示启动页。"
            )
        else:
            state = "degraded"
            missing = [str(item.get("path", "")) for item in report.get("problems", [])]
            message = "启动页必需文件未通过自检：" + "、".join(missing[:3]) + "；请用启动器修复。"
        with server.lock:
            server.page_state = {
                "state": state,
                "ok": state == "ready",
                "message": message,
                "restored": restored,
                "checked": report.get("checked", 0),
            }
        _log(
            f"bootcheck state={state} elapsed_ms={(time.perf_counter() - started) * 1000:.0f} "
            f"checked={report.get('checked', 0)} restored={len(restored)}"
        )
        return state == "ready"
    except Exception as exc:  # 失败也要显示启动页并说明具体原因
        with server.lock:
            server.page_state = {
                "state": "degraded",
                "ok": False,
                "message": f"启动页自检异常：{str(exc)[:180]}；请用启动器修复。",
                "restored": restored,
                "checked": 0,
            }
        _log(f"bootcheck state=degraded elapsed_ms={(time.perf_counter() - started) * 1000:.0f} error={exc!r}")
        return False
    finally:
        # 启动页先显示；即使启动页文件有问题，也要让用户看见原因与重试入口。
        server.page_ready.set()


def _run_selfcheck(server: LauncherHTTPServer, reason: str = "startup") -> None:
    """第二层：在独立后台线程检查/修复整个系统，绝不触碰数据库与用户资产。

    该自检只在用户勾选「启动前运行完整自检」并点击启动、或显式调度时执行。
    自检完成不自动离开启动页（未点击时）；若用户已点击启动，则由
    start_pending 在完整自检结束后自动启动。证书只在此处和点击处理中流转。
    """
    started = time.perf_counter()
    auto_enter = False
    issued = False
    state = "degraded"
    try:
        if _integrity is None:
            raise RuntimeError("自检组件不可用")
        report = _integrity.repair_installation(BASE_DIR)
        repair_elapsed = time.perf_counter() - started
        restored = list(report.get("restored", []))
        pending = list(report.get("pending", []))
        failed = list(report.get("failed", []))
        frozen = bool(getattr(sys, "frozen", False))
        exe_name = Path(sys.executable).name
        for item in pending:
            path = str(item.get("path", ""))
            staged = item.get("staged")
            if frozen and path == exe_name and staged:
                server.self_replace_pending = Path(staged)
        real_pending = [
            p for p in pending
            if not (frozen and str(p.get("path", "")) == exe_name)
        ]
        # 只有系统文件全部通过后才有必要启动随包解释器做重依赖导入探测。
        env = {"ok": True}
        probe_elapsed = 0.0
        if report.get("ok") and not real_pending and not failed:
            probe_started = time.perf_counter()
            env = _integrity.run_environment_probe(BASE_DIR)
            probe_elapsed = time.perf_counter() - probe_started
        if report.get("source_error"):
            message = f"未找到可用的 v3 恢复副本：{report['source_error']}；请运行同目录修复程序。"
        elif failed or real_pending or not env.get("ok"):
            message = f"自检发现未能自动修复的问题：失败 {len(failed)}，待处理 {len(real_pending)}；请用修复程序。"
        else:
            state = "ready"
            message = f"系统自检通过，已自动修复 {len(restored)} 项。" if restored else "系统自检通过，核心文件完整。"
            if server.self_replace_pending:
                message += " 启动器更新将在退出后完成。"
        repair_state = {
            "state": state,
            "ok": state == "ready",
            "message": message,
            "restored": restored,
            "pending": real_pending,
            "failed": failed,
            "checked": report.get("checked", 0),
            "environment": env,
            "reason": reason,
            "restored_count": len(restored),
        }
        _log(
            f"selfcheck state={state} reason={reason} elapsed_ms={(time.perf_counter() - started) * 1000:.0f} "
            f"file_repair_ms={repair_elapsed * 1000:.0f} env_probe_ms={probe_elapsed * 1000:.0f} "
            f"checked={report.get('checked', 0)} restored={len(restored)}"
        )
    except Exception as exc:  # 自检失败也要保持图形界面可用并说明原因
        repair_state = {
            "state": "degraded",
            "ok": False,
            "message": f"系统自检异常：{str(exc)[:240]}；请用修复程序。",
            "restored": [],
            "pending": [],
            "failed": [],
            "checked": 0,
            "reason": reason,
        }
        _log(f"selfcheck state=degraded reason={reason} error={exc!r}")

    # 发布结果与自动启动决策在同一临界区完成，避免点击/超时/领证交错。
    saved = False
    with server.lock:
        server.repair_state = repair_state
        server.checking = False
        if state == "ready":
            # 记录完整自检完成时间：同一启动器进程内 TTL 到期前回到启动页，
            # 可以直接沿用这份结果重新签发凭证，不必再等一次全量自检。
            issued_at = server.certificate.now()
            expires_at = issued_at + server.certificate.ttl_seconds
            server.full_check_at = time.monotonic()
            server.full_check_report = dict(repair_state)
            token = server.certificate.issue(expires_at=expires_at)
            issued = True
            # 加密持久化到本地：下次进入启动页（含启动器重启后）TTL 内直接
            # 复用本次自检结果，无需再次等待耗时的主页/环境自检。
            saved = _save_persisted_credential(
                issued_at, expires_at, server.certificate.ttl_seconds
            )
            if server.start_pending and server.action != "exit":
                if _find_python():
                    # 自检完成且用户已点击：凭证签发后立即消费，不把凭证暴露给页面。
                    auto_enter = server.certificate.consume(token)
                    if auto_enter:
                        server.start_pending = False
                        server.starting = True
                else:
                    server.start_pending = False
                    server.starting = False
        else:
            server.certificate.revoke()
            server.start_pending = False
            server.starting = False
            _clear_persisted_credential()
        pending_start = auto_enter
    if issued:
        _log(
            f"home certificate issued ttl_seconds={server.certificate.ttl_seconds:.0f} "
            f"credential_saved={saved} auto_enter={pending_start}"
        )
    if pending_start:
        _log("selfcheck ready and start pending: starting main service automatically")
        server.request_stop("start")


# ---------------- 入口 ----------------
class _Args:
    wait_port = False
    no_browser = False
    no_dialog = False


def _parse_args(argv: list[str]) -> _Args:
    args = _Args()
    for item in argv:
        if item in ("--wait-port", "--wait_port"):
            args.wait_port = True
        elif item in ("--no-browser", "--no_browser"):
            args.no_browser = True
        elif item in ("--no-dialog", "--no_dialog"):
            args.no_dialog = True
    return args


def run(argv: list[str] | None = None) -> int:
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))
    _log(
        f"launcher start pid={os.getpid()} frozen={getattr(sys, 'frozen', False)} "
        f"host={HOST} port={PORT} wait_port={args.wait_port} no_browser={args.no_browser}"
    )

    if not _acquire_single_instance():
        _log("another launcher is running for this port; open existing UI")
        if not args.no_browser:
            _wait_for_service(10.0)
            _open_ui()
        return 0
    # 启动器新进程不继承上一次窗口关闭留下的标记，避免误退出。
    _discard_window_close_flag()

    if not args.wait_port:
        # 主服务已在运行（例如手动 uvicorn 启动或旧实例）：只打开界面
        if _main_running() or _launcher_running():
                _log("service already running; just open UI")
                if not args.no_browser:
                    _open_ui()
                return 0

    try:
        server = _bind_launcher(25.0 if args.wait_port else 2.0)
    except OSError as exc:
        if not args.wait_port and (_main_running() or _launcher_running()):
            if not args.no_browser:
                _open_ui()
            return 0
        _fatal(
            f"无法监听端口 {PORT}：{exc}\n\n该端口可能被其他程序占用。"
            f"可在 backend\\.env 中设置 MET_PORT 后重试。",
            show_dialog=not args.no_dialog and not args.wait_port,
        )
        return 1

    carried_self_replace: Path | None = None
    cached_check_at: float | None = None
    cached_check_report: dict | None = None
    while True:
        try:
            if carried_self_replace:
                server.self_replace_pending = carried_self_replace
            # 阶段 1：启动页必需文件自检通过后，窗口才显示；此步只读极少量文件。
            boot_ok = _run_boot_check(server)
            ttl = server.certificate.ttl_seconds
            persisted = _load_persisted_credential(ttl) if boot_ok else None
            remaining = (
                ttl - (time.monotonic() - cached_check_at)
                if cached_check_at is not None
                else 0.0
            )
            if boot_ok and persisted is not None:
                # 本地加密凭证仍在 TTL 内（启动器重启后同样有效）：不重跑
                # 主页/环境自检，直接按剩余 TTL 签发一次性启动凭证。
                left = max(0.0, persisted["expires_at"] - time.time())
                report = dict(cached_check_report or {})
                report.update(
                    {
                        "state": "ready",
                        "ok": True,
                        "message": f"上次系统自检仍在有效期内，启动凭证有效（约 {int(left)} 秒内可直接启动）。",
                        "restored": [],
                        "pending": [],
                        "failed": [],
                    }
                )
                with server.lock:
                    server.repair_state = report
                    server.checking = False
                    server.main_check_reason = "cached"
                    server.certificate.issue(expires_at=persisted["expires_at"])
                _log(
                    f"selfcheck cache hit remaining_seconds={int(left)} "
                    "certificate_issued=True source=persistent"
                )
            elif boot_ok and remaining > 1.0:
                # 持久化写盘失败时的同进程回退：沿用内存中的上次完整自检结果。
                report = dict(cached_check_report or {})
                report.update(
                    {
                        "state": "ready",
                        "ok": True,
                        "message": f"上次系统自检仍在有效期内，启动凭证有效（约 {int(remaining)} 秒内可直接启动）。",
                        "restored": [],
                        "pending": [],
                        "failed": [],
                    }
                )
                with server.lock:
                    server.repair_state = report
                    server.checking = False
                    server.main_check_reason = "cached"
                    server.certificate.issue()
                _log(
                    f"selfcheck cache hit remaining_seconds={int(remaining)} "
                    "certificate_issued=True source=memory"
                )
            else:
                # 阶段 2 是可选的：默认不自动执行耗时的完整自检；用户勾选
                # 「启动前运行完整自检」后点击启动才会执行（见 do_POST /api/system/start）。
                message = (
                    "未执行完整自检（可选）：可直接启动；如需校验并修复系统文件，"
                    "请勾选「启动前运行完整自检」后再启动。"
                )
                if not boot_ok:
                    message = "启动页必需文件自检未通过；请勾选「启动前运行完整自检」后点击启动进行修复。"
                with server.lock:
                    server.repair_state = {
                        "state": "idle",
                        "ok": False,
                        "message": message,
                        "restored": [],
                        "pending": [],
                        "failed": [],
                        "checked": 0,
                    }
                    server.checking = False
                    server.main_check_reason = None
                _log("selfcheck skipped: optional and not requested yet")
            if not args.no_browser:
                threading.Thread(
                    target=lambda s=server: (s.page_ready.wait(3.0), _open_ui()), daemon=True
                ).start()
            server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            server.server_close()
            return 0
        action = server.action
        with server.lock:
            ready_after = server.repair_state.get("state") == "ready"
            full_at = server.full_check_at
            full_report = (
                dict(server.full_check_report) if server.full_check_report else None
            )
        if full_at is not None and ready_after:
            cached_check_at = full_at
            cached_check_report = full_report
        elif not ready_after:
            cached_check_at = None
            cached_check_report = None
        if getattr(server, "self_replace_pending", None):
            carried_self_replace = server.self_replace_pending
        server.server_close()
        _log(f"launcher yielded port, action={action} self_replace={'yes' if carried_self_replace else 'no'}")
        if action != "start":
            break
        error = _run_main_session()
        if error:
            _set_last_error(error)
            cached_check_at = None
            cached_check_report = None
            _clear_persisted_credential()
        if _window_close_requested():
            # 用户在窗口上点了关闭：主服务已随停服请求退出，启动器也一并退出。
            _log("window closed: exiting launcher with main service")
            break
        # 主服务退出（或启动失败）后重新接管同一端口
        try:
            server = _bind_launcher(25.0)
        except OSError as exc:
            _fatal(
                f"主服务已退出，但启动器无法重新监听端口 {PORT}：{exc}",
                show_dialog=not args.no_dialog,
            )
            return 1
    _log("launcher exit")
    pending = carried_self_replace or getattr(server, "self_replace_pending", None)
    if pending and _integrity is not None and getattr(sys, "frozen", False):
        _integrity.schedule_self_replacement(pending, Path(sys.executable).resolve())
    return 0


def main() -> None:
    try:
        code = run()
    except Exception as exc:  # noqa: BLE001
        _log(f"launcher crashed: {exc!r}")
        _fatal(f"启动器异常退出：{exc}", show_dialog=False)
        code = 1
    raise SystemExit(code)


if __name__ == "__main__":
    main()
