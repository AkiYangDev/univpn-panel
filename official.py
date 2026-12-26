"""Interact only with the configured UniVPN window; do not type credentials."""

import sys, time, subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import profiles as cfg
import psutil


def matches(pid, exe):
    try:
        return Path(psutil.Process(pid).exe()).resolve() == exe.resolve()
    except (OSError, psutil.Error):
        return False


def run(mode, g):
    import win32gui, win32process
    from pywinauto import Desktop

    exe = Path(g["exe"])
    profile = g["profile"]
    if exe.name.lower() != "univpn.exe" or cfg.sites().get(profile) != g["gateway"]:
        return "profile"
    pids = {
        p.pid
        for p in psutil.process_iter(["name"])
        if (p.info["name"] or "").lower() == "univpn.exe"
    }
    if not pids:
        if mode == "check":
            return "unavailable"
        last = cfg.field(
            cfg.read_ini(cfg.OFFICIAL / "sysconfig.ini"), "ClientLastAccessSession"
        )
        if mode == "connect" and last != profile + ".ini":
            return "profile"
        subprocess.Popen([str(exe)], cwd=exe.parent)
        time.sleep(4)
        pids = {
            p.pid
            for p in psutil.process_iter(["name"])
            if (p.info["name"] or "").lower() == "univpn.exe"
        }
    desktop = Desktop(backend="uia")
    handles = []

    def locate(hwnd, _):
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        if (
            pid in pids
            and matches(pid, exe)
            and (
                win32gui.IsWindowVisible(hwnd)
                or win32gui.GetWindowText(hwnd) == "UniVPN"
            )
        ):
            handles.append(hwnd)

    win32gui.EnumWindows(locate, None)
    roots = [desktop.window(handle=h).wrapper_object() for h in handles]
    (main,) = [w for w in roots if w.element_info.automation_id == "MainUI"]
    if mode == "open" or mode == "connect" and not main.descendants():
        win32gui.ShowWindow(main.handle, 9)
        if mode == "open":
            return "opened"
        time.sleep(1)
    if any(w.is_visible() and w.handle != main.handle for w in roots) or any(
        w.is_visible() for w in main.descendants(control_type="Window")
    ):
        return "dialog"

    def value(label):
        (item,) = [
            x
            for x in main.descendants()
            if x.element_info.automation_id == "MainUI.frame.w_left." + label
        ]
        return item.window_text().strip()

    if value("label_netName") != profile:
        return "profile"
    buttons = [
        b
        for b in main.descendants(control_type="Button")
        if b.is_visible() and b.is_enabled()
    ]
    if any(b.window_text().strip() in ("断开连接", "Disconnect") for b in buttons):
        return "online"
    if value("lb_username") not in ("", g["user"]):
        return "account"
    connect = [b for b in buttons if b.window_text().strip() in ("连接", "Connect")]
    if len(connect) != 1:
        return "dialog"
    if mode == "connect":
        if (
            cfg.sites().get(profile) != g["gateway"]
            or value("label_netName") != profile
        ):
            return "profile"
        print("invoking", flush=True)
        connect[0].invoke()
        return "connecting"
    return "ready"


if __name__ == "__main__":
    try:
        groups = cfg.groups()
        if sys.argv[3] != cfg.digest(groups):
            raise ValueError()
        print(run(sys.argv[1], groups[int(sys.argv[2])]))
    except Exception:
        print("unavailable")
