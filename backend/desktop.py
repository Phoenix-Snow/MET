"""桌面窗口宿主：pywebview 无边框窗口 + 页面自绘标题栏。

由启动器（backend.launcher._open_ui）用 pythonw 拉起：
    pythonw.exe -X utf8 -m backend.desktop --url http://127.0.0.1:8765/?t=...

窗口本身没有系统标题栏（frameless），页面顶部的 .app-titlebar 提供品牌与
最小化 / 最大化 / 关闭按钮；拖拽、边缘缩放、最大化、还原都通过 pywebview 的 JS API
回调到本模块，用 Win32 API 直接操作窗口（SetWindowPos / ShowWindow / GetMonitorInfoW）。
同一端口只允许一个窗口宿主：重复拉起时只唤起已有窗口，不新开窗口。
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

APP_NAME = "气象数智协作系统"
APP_USER_MODEL_ID = "MetMultiAgent.System.Desktop.1"

IS_WINDOWS = os.name == "nt"

TITLEBAR_H = 46          # 与 titlebar.css 中 --titlebar-h 保持一致
MIN_W, MIN_H = 1000, 640
DEFAULT_W, DEFAULT_H = 1280, 860


def _resolve_base_dir() -> Path:
    env = os.environ.get("MET_APP_ROOT", "").strip()
    if env:
        return Path(env).resolve()
    return Path(__file__).resolve().parent.parent


BASE_DIR = _resolve_base_dir()
RUNTIME_DIR = Path(os.environ.get("MET_RUNTIME_DIR", str(BASE_DIR / "runtime")))
FRONTEND_DIR = BASE_DIR / "backend" / "frontend"
PORT = int(os.environ.get("MET_PORT", "8765"))
LOG_FILE = RUNTIME_DIR / "window.log"
WINDOW_CLOSE_FLAG = RUNTIME_DIR / "window_close.flag"

MUTEX_NAME = f"Local\\MetMultiAgentWindow-port{PORT}"
EVENT_NAME = f"Local\\MetMultiAgentWindowEvent-port{PORT}"

_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_NOMOVE = 0x0002
_SWP_NOSIZE = 0x0001
_SWP_SHOWWINDOW = 0x0040
_SW_SHOW = 5
_SW_MINIMIZE = 6
_SW_RESTORE = 9
_VK_LBUTTON = 1
_WM_CLOSE = 0x0010
_WM_SETICON = 0x0080


def _log(message: str) -> None:
    try:
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n"
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception:
        pass


def _local_api(
    path: str, method: str = "GET", headers: dict | None = None, timeout: float = 1.5
) -> tuple[int | None, dict | None]:
    """调用本机启动器/主服务接口（仅 127.0.0.1）。"""
    url = f"http://127.0.0.1:{PORT}/{path.lstrip('/')}"
    data = b"{}" if method == "POST" else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (仅本机)
            raw = resp.read()
            body = json.loads(raw.decode("utf-8", errors="replace")) if raw else None
            return resp.status, body if isinstance(body, dict) else None
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception:
        return None, None


def _write_close_flag() -> bool:
    try:
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        WINDOW_CLOSE_FLAG.write_text(str(time.time()), encoding="utf-8")
        return True
    except OSError as exc:
        _log(f"window close flag failed: {exc!r}")
        return False


def _clear_close_flag() -> None:
    try:
        WINDOW_CLOSE_FLAG.unlink(missing_ok=True)
    except OSError:
        pass


def _request_full_shutdown(max_wait: float = 25.0) -> None:
    """用户关闭窗口后，彻底退出主服务与启动器（不留后台进程）。

    - 端口由启动器（启动页）接管：调用 /api/launcher/exit；启动器正忙启动时
      稍候重试，等它进入启动或回到启动页。
    - 端口由主服务接管：写“窗口已关闭”标记让启动器在主服务退出后一并退出，
      再带确认头调用 /api/system/shutdown。
    """
    deadline = time.time() + max_wait
    unreachable_since: float | None = None
    while True:
        status, data = _local_api("api/launcher-status", timeout=1.2)
        mode = data.get("mode") if isinstance(data, dict) else None
        if mode == "launcher":
            unreachable_since = None
            busy = bool(data.get("starting") or data.get("start_pending"))
            if busy:
                if time.time() >= deadline:
                    _log("window closed: launcher busy starting; giving up")
                    return
                time.sleep(0.4)
                continue
            code, _ = _local_api("api/launcher/exit", method="POST", timeout=2.0)
            _log(f"window closed: launcher exit requested status={code}")
            if code is not None and 200 <= code < 300:
                return
            if code == 409:
                if time.time() >= deadline:
                    return
                time.sleep(0.4)
                continue
            return
        # 主服务模式（或端口交接瞬间无人监听）：先标记让启动器随主服务退出。
        _write_close_flag()
        code, _ = _local_api(
            "api/system/shutdown",
            method="POST",
            headers={"X-Exit-Confirm": "1"},
            timeout=2.0,
        )
        if code is not None and 200 <= code < 300:
            _log(f"window closed: main shutdown requested status={code}")
            return
        _clear_close_flag()
        fallback_code = _local_api("api/launcher/exit", method="POST", timeout=1.0)[0]
        if fallback_code in (200, 409):
            return
        if status is None and fallback_code is None:
            # 端口交接瞬间两个服务都还没监听：给主服务一点启动时间；
            # 长时间无人监听说明服务本就已退出，不必继续等待。
            unreachable_since = unreachable_since or time.time()
            if time.time() - unreachable_since > 10.0:
                _log("window closed: no local service reachable; nothing to stop")
                return
        else:
            unreachable_since = None
        if time.time() >= deadline:
            _log(f"window closed: full shutdown not confirmed status={status}")
            return
        time.sleep(0.4)


if IS_WINDOWS:
    from ctypes import wintypes as wt

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class RECT(ctypes.Structure):
        _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wt.LONG), ("y", wt.LONG)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("rcMonitor", RECT),
            ("rcWork", RECT),
            ("dwFlags", wt.DWORD),
        ]

    _ENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    user32.EnumWindows.argtypes = [_ENUMPROC, wt.LPARAM]
    user32.EnumWindows.restype = wt.BOOL
    user32.IsWindowVisible.argtypes = [wt.HWND]
    user32.IsWindowVisible.restype = wt.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD
    user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
    user32.GetWindowRect.restype = wt.BOOL
    user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.SetWindowPos.restype = wt.BOOL
    user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wt.BOOL
    user32.IsIconic.argtypes = [wt.HWND]
    user32.IsIconic.restype = wt.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
    user32.GetCursorPos.restype = wt.BOOL
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
    user32.MonitorFromWindow.restype = wt.HMONITOR
    user32.MonitorFromPoint.argtypes = [POINT, wt.DWORD]
    user32.MonitorFromPoint.restype = wt.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = wt.BOOL
    user32.GetDpiForWindow.argtypes = [wt.HWND]
    user32.GetDpiForWindow.restype = wt.UINT
    user32.SetForegroundWindow.argtypes = [wt.HWND]
    user32.SetForegroundWindow.restype = wt.BOOL
    user32.BringWindowToTop.argtypes = [wt.HWND]
    user32.BringWindowToTop.restype = wt.BOOL
    user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.PostMessageW.restype = wt.BOOL
    user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.LoadImageW.restype = wt.HANDLE
    user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.SendMessageW.restype = ctypes.c_ssize_t
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.SwitchToThisWindow.argtypes = [wt.HWND, wt.BOOL]
    user32.SwitchToThisWindow.restype = None


def _cursor_pos() -> "POINT":
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt


def _window_rect(hwnd) -> "RECT":
    rect = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect


def _set_dpi_awareness() -> None:
    if not IS_WINDOWS:
        return
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wt.BOOL
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def _set_app_user_model_id() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


class WindowController:
    """用 Win32 直接控制 pywebview 的 WinForms 窗口。"""

    def __init__(self) -> None:
        self.hwnd = None
        self._lock = threading.RLock()
        self._maximized = False
        self._restore_rect: tuple[int, int, int, int] | None = None
        self._hicons: list[int] = []

    # ---------- 窗口发现 ----------
    def start_finder(self) -> None:
        threading.Thread(target=self._finder, daemon=True).start()

    def _finder(self) -> None:
        pid = os.getpid()
        deadline = time.time() + 30.0
        while time.time() < deadline and self.hwnd is None:
            found: list[int] = []

            def _callback(hwnd, _lparam):
                wpid = wt.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
                if wpid.value == pid and user32.IsWindowVisible(hwnd):
                    rect = _window_rect(hwnd)
                    if (rect.right - rect.left) > 320 and (rect.bottom - rect.top) > 200:
                        found.append(hwnd)
                return True

            try:
                user32.EnumWindows(_ENUMPROC(_callback), 0)
            except Exception:
                pass
            if found:
                self._attach(found[0])
                return
            time.sleep(0.05)

    def _attach(self, hwnd: int) -> None:
        with self._lock:
            if self.hwnd:
                return
            self.hwnd = hwnd
        _log(f"window attached hwnd={int(hwnd)}")
        try:
            self._install_icon(hwnd)
        except Exception as exc:  # noqa: BLE001
            _log(f"install icon failed: {exc!r}")
        try:
            self._fit_initial(hwnd)
        except Exception as exc:  # noqa: BLE001
            _log(f"initial fit failed: {exc!r}")

    # ---------- 基础几何 ----------
    def _scale(self, hwnd) -> float:
        try:
            dpi = user32.GetDpiForWindow(hwnd) or 96
            return max(0.5, min(4.0, dpi / 96.0))
        except Exception:
            return 1.0

    def _monitor_info(self, hwnd) -> MONITORINFO:
        monitor = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(monitor, ctypes.byref(info))
        return info

    def _work_for_point(self, x: int, y: int) -> tuple[int, int, int, int] | None:
        monitor = user32.MonitorFromPoint(POINT(x, y), 2)
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            work = info.rcWork
            return (work.left, work.top, work.right - work.left, work.bottom - work.top)
        return None

    def _install_icon(self, hwnd) -> None:
        icon_path = FRONTEND_DIR / "favicon.ico"
        if not icon_path.is_file():
            icon_path = FRONTEND_DIR / "logo.ico"
        if not icon_path.is_file():
            return
        LR_LOADFROMFILE = 0x00000010
        IMAGE_ICON = 1
        cx_big = user32.GetSystemMetrics(11)   # SM_CXICON
        cy_big = user32.GetSystemMetrics(12)   # SM_CYICON
        cx_small = user32.GetSystemMetrics(49)  # SM_CXSMICON
        cy_small = user32.GetSystemMetrics(50)  # SM_CYSMICON
        big = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, cx_big, cy_big, LR_LOADFROMFILE)
        small = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, cx_small, cy_small, LR_LOADFROMFILE)
        if big:
            user32.SendMessageW(hwnd, _WM_SETICON, 1, int(big))
            self._hicons.append(int(big))
        if small:
            user32.SendMessageW(hwnd, _WM_SETICON, 0, int(small))
            self._hicons.append(int(small))

    def _fit_initial(self, hwnd) -> None:
        scale = self._scale(hwnd)
        info = self._monitor_info(hwnd)
        work = info.rcWork
        ww = max(320, work.right - work.left)
        wh = max(240, work.bottom - work.top)
        w = min(int(DEFAULT_W * scale), int(ww * 0.94))
        h = min(int(DEFAULT_H * scale), int(wh * 0.92))
        w = max(w, min(int(MIN_W * scale), ww))
        h = max(h, min(int(MIN_H * scale), wh))
        x = work.left + max(0, (ww - w) // 2)
        y = work.top + max(0, (wh - h) // 2)
        user32.SetWindowPos(hwnd, None, int(x), int(y), int(w), int(h), _SWP_NOZORDER | _SWP_NOACTIVATE)

    # ---------- 窗口操作 ----------
    def minimize(self) -> None:
        hwnd = self.hwnd
        if hwnd:
            user32.ShowWindow(hwnd, _SW_MINIMIZE)

    def _apply_maximized_rect(self, hwnd) -> None:
        info = self._monitor_info(hwnd)
        work = info.rcWork
        user32.SetWindowPos(
            hwnd, None, work.left, work.top, work.right - work.left, work.bottom - work.top,
            _SWP_NOZORDER | _SWP_NOACTIVATE,
        )

    def _restore_from_maximized(self, hwnd) -> None:
        scale = self._scale(hwnd)
        min_w, min_h = int(MIN_W * scale), int(MIN_H * scale)
        rect = self._restore_rect
        if not rect:
            info = self._monitor_info(hwnd)
            work = info.rcWork
            w = int((work.right - work.left) * 0.86)
            h = int((work.bottom - work.top) * 0.86)
            w = max(min_w, min(w, work.right - work.left))
            h = max(min_h, min(h, work.bottom - work.top))
            rect = (
                work.left + ((work.right - work.left) - w) // 2,
                work.top + ((work.bottom - work.top) - h) // 2,
                w, h,
            )
        x, y, w, h = rect
        w = max(min_w, w)
        h = max(min_h, h)
        # 确保还原后的窗口仍与某个显示器的工作区有交集
        mask_x = x + w // 2
        mask_y = y + 30
        if self._work_for_point(mask_x, mask_y) is None:
            info = self._monitor_info(hwnd)
            work = info.rcWork
            x = work.left + ((work.right - work.left) - w) // 2
            y = work.top + ((work.bottom - work.top) - h) // 2
        user32.SetWindowPos(hwnd, None, int(x), int(y), int(w), int(h), _SWP_NOZORDER | _SWP_NOACTIVATE)
        self._maximized = False

    def toggle_maximize(self) -> bool:
        with self._lock:
            hwnd = self.hwnd
            if not hwnd:
                return False
            if self._maximized:
                self._restore_from_maximized(hwnd)
                return False
            rect = _window_rect(hwnd)
            self._restore_rect = (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
            self._maximized = True
            self._apply_maximized_rect(hwnd)
            return True

    def is_maximized(self) -> bool:
        return self._maximized

    def state(self) -> dict:
        hwnd = self.hwnd
        minimized = bool(hwnd and user32.IsIconic(hwnd))
        return {"maximized": self._maximized, "minimized": minimized}

    def close(self) -> None:
        hwnd = self.hwnd
        if hwnd:
            user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)

    def raise_to_front(self) -> None:
        with self._lock:
            hwnd = self.hwnd
            if not hwnd:
                return
            try:
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, _SW_RESTORE)
                user32.ShowWindow(hwnd, _SW_SHOW)
                if self._maximized:
                    self._apply_maximized_rect(hwnd)
                user32.SetWindowPos(hwnd, wt.HWND(-1), 0, 0, 0, 0, _SWP_NOMOVE | _SWP_NOSIZE | _SWP_SHOWWINDOW)
                user32.SetWindowPos(hwnd, wt.HWND(-2), 0, 0, 0, 0, _SWP_NOMOVE | _SWP_NOSIZE | _SWP_SHOWWINDOW)
                user32.SetForegroundWindow(hwnd)
                user32.BringWindowToTop(hwnd)
                try:
                    user32.SwitchToThisWindow(hwnd, True)
                except Exception:
                    pass
            except Exception as exc:  # noqa: BLE001
                _log(f"raise_to_front failed: {exc!r}")

    # ---------- 拖动与缩放（在 pywebview 的 JS API 线程中阻塞运行） ----------
    def start_move(self) -> bool:
        if not self._lock.acquire(blocking=False):
            return self._maximized
        try:
            hwnd = self.hwnd
            if not hwnd:
                return False
            if self._maximized:
                restore = self._restore_rect
                scale = self._scale(hwnd)
                cur = _cursor_pos()
                rect = _window_rect(hwnd)
                ratio = (cur.x - rect.left) / max(1, rect.right - rect.left)
                grab_y = cur.y - rect.top
                grab_y = max(0, min(grab_y, int(TITLEBAR_H * scale)))
                if restore:
                    x = int(cur.x - ratio * restore[2])
                    y = int(cur.y - grab_y)
                    self._maximized = False
                    user32.SetWindowPos(
                        hwnd, None, x, y, restore[2], restore[3], _SWP_NOZORDER | _SWP_NOACTIVATE
                    )
                else:
                    self._restore_from_maximized(hwnd)
            start_rect = _window_rect(hwnd)
            start = _cursor_pos()
            width = start_rect.right - start_rect.left
            height = start_rect.bottom - start_rect.top
            while user32.GetAsyncKeyState(_VK_LBUTTON) & 0x8000:
                cur = _cursor_pos()
                user32.SetWindowPos(
                    hwnd, None,
                    start_rect.left + (cur.x - start.x),
                    start_rect.top + (cur.y - start.y),
                    width, height, _SWP_NOZORDER | _SWP_NOACTIVATE,
                )
                time.sleep(0.008)
            # 拖到某个显示器工作区顶边：吸附最大化
            cur = _cursor_pos()
            work = self._work_for_point(cur.x, cur.y)
            if work and cur.y <= work[1] + 3:
                rect = _window_rect(hwnd)
                self._restore_rect = (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
                self._maximized = True
                self._apply_maximized_rect(hwnd)
            return self._maximized
        finally:
            self._lock.release()

    def start_resize(self, edge: str) -> bool:
        edge = str(edge or "").lower()
        if not edge or any(ch not in "nesw" for ch in edge):
            return False
        if not self._lock.acquire(blocking=False):
            return False
        try:
            hwnd = self.hwnd
            if not hwnd or self._maximized:
                return False
            scale = self._scale(hwnd)
            min_w, min_h = int(MIN_W * scale), int(MIN_H * scale)
            start_rect = _window_rect(hwnd)
            start = _cursor_pos()
            while user32.GetAsyncKeyState(_VK_LBUTTON) & 0x8000:
                cur = _cursor_pos()
                dx = cur.x - start.x
                dy = cur.y - start.y
                left, top, right, bottom = start_rect.left, start_rect.top, start_rect.right, start_rect.bottom
                if "e" in edge:
                    right = max(left + min_w, right + dx)
                if "w" in edge:
                    left = min(right - min_w, left + dx)
                if "s" in edge:
                    bottom = max(top + min_h, bottom + dy)
                if "n" in edge:
                    top = min(bottom - min_h, top + dy)
                user32.SetWindowPos(
                    hwnd, None, left, top, right - left, bottom - top, _SWP_NOZORDER | _SWP_NOACTIVATE
                )
                time.sleep(0.008)
            return True
        finally:
            self._lock.release()


class WindowApi:
    """暴露给页面 JS 的 window.pywebview.api 方法。"""

    def __init__(self, controller: WindowController) -> None:
        self._controller = controller

    def minimize(self) -> bool:
        self._controller.minimize()
        return True

    def toggle_maximize(self) -> bool:
        return self._controller.toggle_maximize()

    def is_maximized(self) -> bool:
        return self._controller.is_maximized()

    def state(self) -> dict:
        return self._controller.state()

    def close(self) -> bool:
        self._controller.close()
        return True

    def start_move(self) -> bool:
        return self._controller.start_move()

    def start_resize(self, edge: str = "se") -> bool:
        return self._controller.start_resize(edge)


# ---------------- 单实例 + 唤起已有窗口 ----------------
def _acquire_window_instance(event_name: str):
    """返回 (mutex, event)；已有实例时发出唤起信号并返回 (None, None)。"""
    if not IS_WINDOWS:
        return None, None
    k32 = kernel32
    k32.OpenEventW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
    k32.OpenEventW.restype = wt.HANDLE
    k32.SetEvent.argtypes = [wt.HANDLE]
    k32.SetEvent.restype = wt.BOOL
    k32.CloseHandle.argtypes = [wt.HANDLE]
    k32.CloseHandle.restype = wt.BOOL
    mutex = k32.CreateMutexW(None, False, MUTEX_NAME)
    if mutex and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        k32.CloseHandle(mutex)
        for _ in range(30):
            ev = k32.OpenEventW(0x0002, False, event_name)  # EVENT_MODIFY_STATE
            if ev:
                try:
                    k32.SetEvent(ev)
                finally:
                    k32.CloseHandle(ev)
                break
            time.sleep(0.05)
        return None, None
    event = kernel32.CreateEventW(None, False, False, event_name)
    return mutex, event


def _watch_reveal(event, controller: WindowController) -> None:
    k32 = kernel32
    k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    k32.WaitForSingleObject.restype = wt.DWORD
    while True:
        result = k32.WaitForSingleObject(event, 0xFFFFFFFF)
        if result == 0:
            try:
                controller.raise_to_front()
            except Exception as exc:  # noqa: BLE001
                _log(f"reveal failed: {exc!r}")
        else:
            time.sleep(0.05)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=APP_NAME + " 桌面窗口")
    parser.add_argument("--url", required=True, help="要打开的页面（启动页或主页）")
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    _log(f"window host start pid={os.getpid()} url={args.url} frozen={getattr(sys, 'frozen', False)}")

    if not IS_WINDOWS:
        _log("desktop host only supports Windows")
        return 1
    _set_dpi_awareness()
    _set_app_user_model_id()

    mutex, event = _acquire_window_instance(EVENT_NAME)
    if not mutex:
        _log("another window host is running; reveal signaled")
        return 0

    try:
        import webview
    except Exception as exc:  # noqa: BLE001
        _log(f"pywebview import failed: {exc!r}")
        return 1

    controller = WindowController()
    api = WindowApi(controller)
    icon = FRONTEND_DIR / "favicon.ico"
    if not icon.is_file():
        icon = FRONTEND_DIR / "logo.ico"

    webview.create_window(
        APP_NAME,
        url=args.url,
        js_api=api,
        width=DEFAULT_W,
        height=DEFAULT_H,
        min_size=(MIN_W, MIN_H),
        frameless=True,
        easy_drag=False,
        resizable=True,
        focus=True,
        shadow=True,
        background_color="#07111e",
        text_select=True,
        zoomable=True,
        confirm_close=False,
    )

    def _on_started() -> None:
        controller.start_finder()
        if event:
            threading.Thread(target=_watch_reveal, args=(event, controller), daemon=True).start()

    window_closed = False
    try:
        webview.start(
            _on_started,
            gui=None,
            debug=False,
            private_mode=False,
            storage_path=str(RUNTIME_DIR / "webview"),
            icon=str(icon) if icon.is_file() else None,
        )
        window_closed = True
    finally:
        _log("window host exit")
    if window_closed:
        _request_full_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
