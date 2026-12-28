"""AuthData 桌面端入口：无边框原生窗口 + 本地 FastAPI 服务

窗口用 pywebview（Windows 上就是 Edge WebView2）绘制，标题栏由页面自己画，
所以整块界面是同一个底色，不再有系统灰条。系统边框被去掉后，这里再补回
可缩放的窗口样式，保证拖边角能改大小、双击标题栏能最大化。

启动：F:\\deep learning__venv\\venv\\Scripts\\pythonw.exe app\\desktop.py
"""
from __future__ import annotations

import ctypes
import os
import socket
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
ICON_PATH = PROJECT_DIR / "assets" / "icon.ico"
CACHE_DIR = PROJECT_DIR / ".webview"

import webview  # noqa: E402

from dataflow import cluster  # noqa: E402
from main import HOST, PORT, app as fastapi_app  # noqa: E402

WINDOW_TITLE = "AuthData"
WINDOW_W, WINDOW_H = 1180, 800
WINDOW_MIN = (920, 640)
BG_COLOR = "#070b14"

GWL_STYLE = -16
WS_THICKFRAME = 0x00040000
WS_MAXIMIZEBOX = 0x00010000
WS_MINIMIZEBOX = 0x00020000
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWCP_ROUND = 2
SW_RESTORE = 9

_user32 = ctypes.windll.user32
_dwmapi = ctypes.windll.dwmapi


def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def _serve() -> None:
    import uvicorn

    uvicorn.run(fastapi_app, host=HOST, port=PORT, log_level="warning")


def _wait_ready(timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _port_open(HOST, PORT):
            return True
        time.sleep(0.15)
    return False


def _message_box(text: str) -> None:
    _user32.MessageBoxW(None, text, WINDOW_TITLE, 0x10)


def _focus_existing() -> None:
    """已经有窗口开着时，把那个窗口拎到最前面，而不是再开一个。"""
    hwnd = _user32.FindWindowW(None, WINDOW_TITLE)
    if hwnd:
        _user32.ShowWindow(hwnd, SW_RESTORE)
        _user32.SetForegroundWindow(hwnd)


def _polish_window(window: webview.Window) -> None:
    """补回系统缩放边框、圆角，并把窗口图标换成我们自己的。"""
    window.native.CenterToScreen()
    hwnd = int(window.native.Handle.ToInt64())

    style = _user32.GetWindowLongW(hwnd, GWL_STYLE)
    _user32.SetWindowLongW(
        hwnd,
        GWL_STYLE,
        style | WS_THICKFRAME | WS_MAXIMIZEBOX | WS_MINIMIZEBOX,
    )
    _user32.SetWindowPos(
        hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED
    )

    if ICON_PATH.exists():
        image_icon = 1
        lr_load_from_file = 0x00000010
        wm_seticon = 0x0080
        big = _user32.LoadImageW(None, str(ICON_PATH), image_icon, 32, 32, lr_load_from_file)
        small = _user32.LoadImageW(None, str(ICON_PATH), image_icon, 16, 16, lr_load_from_file)
        if big:
            _user32.SendMessageW(hwnd, wm_seticon, 1, big)
        if small:
            _user32.SendMessageW(hwnd, wm_seticon, 0, small)

    corner = ctypes.c_int(DWMWCP_ROUND)
    _dwmapi.DwmSetWindowAttribute(
        hwnd,
        DWMWA_WINDOW_CORNER_PREFERENCE,
        ctypes.byref(corner),
        ctypes.sizeof(corner),
    )
    # 描边用略亮于底色的深蓝灰，暗色窗口的边缘才不会显得脏
    border = ctypes.c_int(0x00291D11)
    _dwmapi.DwmSetWindowAttribute(
        hwnd, DWMWA_BORDER_COLOR, ctypes.byref(border), ctypes.sizeof(border)
    )


class WindowApi:
    """给页面调用的窗口控制接口。

    注意：pywebview 会递归遍历这个对象的公开属性来生成 JS 桥，
    所以窗口引用必须放私有字段，否则会把整个 .NET 窗口对象都翻一遍。
    """

    def __init__(self) -> None:
        self._win: webview.Window | None = None
        self._hwnd = 0
        self._maximized = False
        self._restore_rect: tuple[int, int, int, int] | None = None

    def _target(self) -> webview.Window:
        if self._win is None:
            self._win = webview.windows[0]
        return self._win

    def minimize(self) -> None:
        self._target().minimize()

    def toggle_max(self) -> bool:
        win = self._target()
        if self._maximized:
            win.restore()
            self._apply_restore_rect()
            return False

        rect = wintypes.RECT()
        _user32.GetWindowRect(self._hwnd, ctypes.byref(rect))
        self._restore_rect = (rect.left, rect.top, rect.right, rect.bottom)
        win.maximize()
        return True

    def _apply_restore_rect(self) -> None:
        """无边框窗口每轮最大化/还原会被系统缩掉一圈，这里把原始矩形按回去。"""
        if not self._restore_rect:
            return
        left, top, right, bottom = self._restore_rect
        width, height = right - left, bottom - top
        for _ in range(8):
            time.sleep(0.03)
            _user32.SetWindowPos(
                self._hwnd,
                0,
                left,
                top,
                width,
                height,
                SWP_NOZORDER | SWP_NOACTIVATE,
            )
            rect = wintypes.RECT()
            _user32.GetWindowRect(self._hwnd, ctypes.byref(rect))
            if abs(rect.right - right) <= 1 and abs(rect.bottom - bottom) <= 1:
                return

    def close(self) -> None:
        self._target().destroy()


def main() -> int:
    if _port_open(HOST, PORT):
        _focus_existing()
        return 0

    threading.Thread(target=_serve, daemon=True).start()
    if not _wait_ready():
        _message_box(f"本地服务没起来，端口 {PORT} 一直没响应。")
        return 1

    api = WindowApi()
    window = webview.create_window(
        WINDOW_TITLE,
        f"http://{HOST}:{PORT}/",
        js_api=api,
        width=WINDOW_W,
        height=WINDOW_H,
        min_size=WINDOW_MIN,
        frameless=True,
        easy_drag=False,
        shadow=True,
        text_select=True,
        background_color=BG_COLOR,
    )
    api._win = window

    def on_shown() -> None:
        _polish_window(window)
        api._hwnd = int(window.native.Handle.ToInt64())

    window.events.shown += on_shown

    def sync_max_state(is_max: bool) -> None:
        api._maximized = is_max
        flag = "true" if is_max else "false"
        window.evaluate_js(f"window.__authdataSyncMax && window.__authdataSyncMax({flag})")

    window.events.maximized += lambda: sync_max_state(True)
    window.events.restored += lambda: sync_max_state(False)

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    webview.start(
        icon=str(ICON_PATH) if ICON_PATH.exists() else None,
        private_mode=False,
        storage_path=str(CACHE_DIR),
    )
    return 0


if __name__ == "__main__":
    code = main()
    # 下面用的是 os._exit，atexit 不会触发，所以在这里显式放手：
    # 关掉窗口就别把集群那 4G 多内存一直挂着
    cluster.release_on_exit()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
