"""Read the active user's WinINet LAN settings without fetching PAC contents."""

import ctypes as c
from ctypes import wintypes as w
import re
import psutil
import profiles as cfg


class Value(c.Union):
    _fields_ = [("flags", w.DWORD), ("string", c.c_void_p), ("time", w.FILETIME)]


class Option(c.Structure):
    _fields_ = [("id", w.DWORD), ("value", Value)]


class List(c.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("connection", w.LPWSTR),
        ("count", w.DWORD),
        ("error", w.DWORD),
        ("options", c.POINTER(Option)),
    ]


def settings():
    for flag in (10, 1):
        options = (Option * 3)()
        for item, code in zip(options, (flag, 2, 4)):
            item.id = code
        data = List(c.sizeof(List), None, 3, 0, options)
        size = w.DWORD(c.sizeof(data))
        if c.windll.wininet.InternetQueryOptionW(
            None, 75, c.byref(data), c.byref(size)
        ):
            try:
                values = [
                    c.wstring_at(o.value.string) if o.value.string else ""
                    for o in options[1:]
                ]
                return options[0].value.flags, *values
            finally:
                for o in options[1:]:
                    if o.value.string:
                        c.windll.kernel32.GlobalFree(c.c_void_p(o.value.string))
    raise OSError("WinINet unavailable")


def analyse(flags, server, pac, ports, listeners, flclash, gateway, wrong, expected):
    notes = []
    manual = bool(flags & 2)
    script = bool(flags & 4)
    auto = bool(flags & 8)
    modes = [
        label
        for enabled, label in [
            (manual, "手动代理"),
            (script, "PAC"),
            (auto, "自动检测"),
        ]
        if enabled
    ]
    notes.append("Windows 系统代理 · " + ("、".join(modes) or "直连"))
    notes.append("FlClash · " + ("检测到相关进程" if flclash else "未检测到相关进程"))
    if script and (manual or flclash):
        notes.append(
            "PAC 和代理同时启用，浏览器可能按脚本分流。请核对 "
            + ("UniVPN 脚本" if "univpn" in pac.lower() else "代理脚本")
            + "，不会影响显式 SSH 代理的选择。"
        )
    if manual:
        for port in sorted(
            set(
                int(x)
                for x in re.findall(
                    r"(?:^|[=;/\s])(?:127\.0\.0\.1|localhost):(\d+)", server.lower()
                )
            )
        ):
            if port in ports:
                notes.append(f"系统代理与 VPN 共用本地端口 {port}，请检查端口用途。")
            if port not in listeners:
                notes.append(f"系统代理本地端口 {port} 未发现 IPv4 监听。")
    if gateway:
        notes.append("网关出口 · " + gateway)
        if re.search("clash|mihomo|wintun|tun adapter", gateway, re.I):
            notes.append("网关流量经过虚拟代理网卡，请核对 TUN 分流规则。")
        if expected:
            notes.append("网关本身也走此 VPN 网卡，请检查是否路由回环。")
    if wrong:
        notes.append(f"{wrong} 台服务器没走指定的 VPN 网卡。请核对目标网段与代理路由。")
    return "\n".join(notes)


def report(g, ports):
    try:
        flags, server, pac = settings()
    except OSError:
        return "无法读取当前用户的系统代理。"
    idx = cfg.best(cfg.endpoint(g["gateway"])[0])
    names = {
        row["ifIndex"]: row["Name"] + " / " + row["InterfaceDescription"]
        for row in cfg.adapters().values()
    }
    adapter = cfg.interface(g["adapter"]) if g["kind"] == "official" else None
    wrong = (
        sum(not adapter or cfg.best(h["ip"]) != adapter for h in g["hosts"])
        if adapter is not None
        else 0
    )
    fl = any(
        re.search("flclash|mihomo", p.info["name"] or "", re.I)
        for p in psutil.process_iter(["name"])
    )
    listeners = {
        r.laddr.port
        for r in psutil.net_connections("tcp4")
        if r.status == "LISTEN" and r.laddr.ip in ("127.0.0.1", "0.0.0.0")
    }
    return analyse(
        flags,
        server,
        pac,
        ports,
        listeners,
        fl,
        names.get(idx),
        wrong,
        bool(idx and idx == adapter),
    )
