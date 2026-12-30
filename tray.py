"""Native taskbar icon. Menu actions use the same guards as the web panel."""

import win32api as api, win32con as c, win32gui as gui
import profiles as cfg
from threading import Lock

_icon = None
_icon_lock = Lock()


def otp_notice(name, remaining):
    with _icon_lock:
        if not _icon:
            return False
        try:
            gui.Shell_NotifyIcon(
                gui.NIM_MODIFY,
                (
                    _icon,
                    1,
                    gui.NIF_INFO | gui.NIF_TIP,
                    0,
                    0,
                    f"服务器 VPN · {name} 等待验证",
                    f"请点击通知，在面板输入本次验证码。还剩约 {remaining} 秒。",
                    10000,
                    f"{name} 需要验证",
                    gui.NIIF_INFO,
                ),
            )
            return True
        except (gui.error, OSError, ValueError, TypeError):
            return False


def clear_notice():
    with _icon_lock:
        if _icon:
            try:
                gui.Shell_NotifyIcon(
                    gui.NIM_MODIFY,
                    (
                        _icon,
                        1,
                        gui.NIF_TIP | gui.NIF_INFO,
                        0,
                        0,
                        "服务器 VPN",
                        "",
                        0,
                        "",
                        0,
                    ),
                )
            except (gui.error, OSError, ValueError, TypeError):
                pass


def run(show, states, action, resume, stop):
    global _icon
    message = c.WM_APP + 8
    taskbar = gui.RegisterWindowMessage("TaskbarCreated")
    icon = gui.LoadImage(
        0,
        str(cfg.ROOT / "vpn.ico"),
        c.IMAGE_ICON,
        0,
        0,
        c.LR_LOADFROMFILE | c.LR_DEFAULTSIZE,
    )

    def install(hwnd, *_):
        gui.Shell_NotifyIcon(
            gui.NIM_ADD,
            (
                hwnd,
                1,
                gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP,
                message,
                icon,
                "服务器 VPN",
            ),
        )
        return 0

    def power(hwnd, msg, w, l):
        if w in (7, 18):
            resume()
        return 1

    def click(hwnd, msg, w, l):
        if l in (c.WM_LBUTTONDBLCLK, c.WM_USER + 5):
            show()
        elif l == c.WM_RBUTTONUP:
            m = gui.CreatePopupMenu()
            try:
                gui.AppendMenu(m, 0, 1, "打开服务器 VPN")
                gui.AppendMenu(m, 0, 2, "立即检测")
                gui.AppendMenu(m, c.MF_SEPARATOR, 0, "")
                for n in states():
                    phase = (
                        "等待验证"
                        if n["otp"]
                        else "正在连接"
                        if n["busy"]
                        else n["phase"]
                    )
                    gui.AppendMenu(
                        m,
                        0,
                        1 if n["otp"] else 10 + n["id"],
                        n["name"]
                        + "    "
                        + phase
                        + ("    / 输入验证码" if n["otp"] else "    / 恢复"),
                    )
                gui.AppendMenu(m, c.MF_SEPARATOR, 0, "")
                gui.AppendMenu(m, 0, 3, "管理本机配置")
                gui.AppendMenu(m, 0, 4, "退出后台巡检")
                x, y = gui.GetCursorPos()
                try:
                    gui.SetForegroundWindow(hwnd)
                except gui.error:
                    pass
                idx = gui.TrackPopupMenu(
                    m, c.TPM_RETURNCMD | c.TPM_RIGHTBUTTON, x, y, 0, hwnd, None
                )
                gui.PostMessage(hwnd, c.WM_NULL, 0, 0)
                if idx == 1:
                    show()
                elif idx:
                    out = action(
                        {2: "scan", 3: "configure", 4: "stop"}.get(idx, "connect"),
                        {"id": idx - 10} if idx >= 10 else {},
                    )
                    if not out["ok"]:
                        gui.MessageBox(hwnd, out["message"], "服务器 VPN", c.MB_OK)
            finally:
                gui.DestroyMenu(m)
        return 0

    wc = gui.WNDCLASS()
    wc.hInstance = api.GetModuleHandle(None)
    wc.lpszClassName = "ServerVPN.Tray"
    wc.lpfnWndProc = {message: click, taskbar: install, c.WM_POWERBROADCAST: power}
    atom = gui.RegisterClass(wc)
    hwnd = gui.CreateWindow(atom, "服务器 VPN", 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None)
    install(hwnd)
    with _icon_lock:
        _icon = hwnd
    try:
        while not stop.wait(0.12):
            if gui.PumpWaitingMessages():
                break
    finally:
        with _icon_lock:
            _icon = None
        gui.Shell_NotifyIcon(gui.NIM_DELETE, (hwnd, 1))
        gui.DestroyWindow(hwnd)
        gui.UnregisterClass(atom, wc.hInstance)
