"""Configuration belongs to the local Windows user. No machine data in the checkout."""

import ctypes
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import uuid
import win32crypt

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ["LOCALAPPDATA"]) / "UniVPNPanel"
CONFIG = DATA / "profiles.json"
OFFICIAL = Path(os.environ["APPDATA"]) / "UniVPN"
BINARIES = {
    "official": ("univpn.exe",),
    "uvpn": ("uvpn.exe",),
    "unispoke": ("unispoke-windows-amd64.exe", "unispoke.exe"),
}
PORT = 18786
ORIGIN = f"http://127.0.0.1:{PORT}"
CWD_FLAGS = subprocess.CREATE_NO_WINDOW


def seal(data, scope):
    return win32crypt.CryptProtectData(data, None, scope.encode(), None, None, 1).hex()


def unseal(blob, scope):
    return win32crypt.CryptUnprotectData(
        bytes.fromhex(blob), scope.encode(), None, None, 1
    )[1]


def identity(g, h=None):
    common = [
        g["kind"],
        g["gateway"],
        g["user"],
        g["exe"],
        g.get("pin", ""),
        g.get("server_name", ""),
        g.get("profile", ""),
        g.get("ca", ""),
    ]
    fields = ["vpn", *common] if h is None else ["ssh", *common, h["ip"], h["user"]]
    return json.dumps(fields, ensure_ascii=True)


def set_secret(obj, scope, text):
    if not text or any(ch in text for ch in "\r\n\0"):
        raise ValueError("密码不能为空或含换行符")
    obj["secret"] = seal(text.encode(), scope)


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def tunnel_key(g):
    # Cosmetic edits or new SSH credentials do not orphan a live process.
    return digest(
        [
            identity(g),
            g.get("port"),
            g.get("adapter"),
            sorted(h["ip"] for h in g["hosts"]),
        ]
    )


def save(file, obj):
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), "utf8")
    tmp.replace(file)


def ipv4(value):
    addr = ipaddress.IPv4Address(value)
    if (
        addr.is_unspecified
        or addr.is_multicast
        or addr.is_loopback
        or addr.is_link_local
        or int(addr) == 2**32 - 1
    ):
        raise ValueError("请填写单播 IPv4 地址")
    return str(addr)


def endpoint(value):
    host, sep, port = value.strip().partition(":")
    if not sep or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise ValueError("请输入 IPv4:端口")
    try:
        return ipv4(host), int(port)
    except ValueError:
        raise ValueError("请检查网关 IPv4 地址和端口。") from None


def read_ini(path):
    data = path.read_bytes()
    for codec in (
        "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig",
        "gb18030",
    ):
        try:
            return data.decode(codec)
        except UnicodeError:
            continue
    return ""


def field(text, key):
    found = re.findall(
        r"(?im)^[ \t]*" + re.escape(key) + r"[ \t]*=[ \t]*([^\r\n]*)", text
    )
    return found[0].strip() if len(found) == 1 else ""


def sites(base=None):
    """Read only endpoint fields from local site files, never the saved login data."""
    out = {}
    for f in (base or OFFICIAL).joinpath("config").glob("*.ini"):
        try:
            text = read_ini(f)
            ip, port = endpoint(
                field(text, "GatewayAddress") + ":" + field(text, "GatewayPort")
            )
            out[f.stem] = f"{ip}:{port}"
        except (OSError, ValueError):
            continue
    return out


def match_site(gateway, profile, entries):
    if profile:
        if entries.get(profile) != gateway:
            raise ValueError(
                "连接名称与本机 UniVPN 保存的网关不匹配，请检查连接或网关。"
            )
        return profile
    matches = [k for k, v in entries.items() if v == gateway]
    if len(matches) != 1:
        raise ValueError("没有唯一匹配的连接，请先在 UniVPN 保存连接，再从列表选择。")
    return matches[0]


def adapters():
    command = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-NetAdapter | Select-Object Name,InterfaceDescription,InterfaceGuid,ifIndex | ConvertTo-Json -Compress"
    ps = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    raw = subprocess.check_output(
        [ps, "-NoProfile", "-NonInteractive", "-Command", command],
        timeout=15,
        creationflags=CWD_FLAGS,
    )
    rows = json.loads(raw.decode("utf-8-sig"))
    return {
        str(uuid.UUID(row["InterfaceGuid"])): row
        for row in (rows if isinstance(rows, list) else [rows])
    }


def interface(guid):
    raw = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(guid).bytes_le)
    luid = ctypes.c_ulonglong()
    idx = ctypes.c_ulong()
    api = ctypes.windll.iphlpapi
    if api.ConvertInterfaceGuidToLuid(ctypes.byref(raw), ctypes.byref(luid)):
        return 0
    if api.ConvertInterfaceLuidToIndex(ctypes.byref(luid), ctypes.byref(idx)):
        return 0
    return idx.value


def best(ip):
    idx = ctypes.c_ulong()
    result = ctypes.windll.iphlpapi.GetBestInterface(
        int.from_bytes(socket.inet_aton(ip), "little"), ctypes.byref(idx)
    )
    return 0 if result else idx.value


def required(text, label):
    if (
        not isinstance(text, str)
        or not text.strip()
        or len(text) > 120
        or any(ord(c) < 32 for c in text)
    ):
        raise ValueError("请检查" + label)
    return text.strip()


def validate(groups):
    if not groups:
        raise ValueError("至少添加一个环境")
    names = set()
    ports = {PORT}
    gates = set()
    for g in groups:
        if type(g.get("verify_login", False)) is not bool:
            raise ValueError("SSH 登录验证开关无效")
        name = required(g["name"], "环境名称")
        if (
            name in names
            or not re.fullmatch(r"[\w .()-]{1,24}", name)
            or name.startswith("-")
            or name == "面板"
        ):
            raise ValueError(
                "环境名称须唯一，最多 24 个字，可用中英文、数字、空格、点、括号、下划线和连字符"
            )
        names.add(name)
        ip, port = endpoint(g["gateway"])
        if g["gateway"] != f"{ip}:{port}" or g["gateway"] in gates:
            raise ValueError("网关地址及端口应唯一并使用标准格式")
        gates.add(g["gateway"])
        kind = g["kind"]
        if kind not in ("official", "uvpn", "unispoke"):
            raise ValueError("未知客户端")
        if g["board"] not in ("dual", "single", "off"):
            raise ValueError("未知设备类型")
        required(g["user"], "VPN 用户名")
        if kind == "official":
            required(g["profile"], "本机连接名称")
            uuid.UUID(g["adapter"])
            if g.get("secret") or g.get("port"):
                raise ValueError("官方客户端不在面板保存 VPN 密码或代理端口")
        else:
            if (
                type(g["port"]) != int
                or not 1024 <= g["port"] <= 65535
                or g["port"] in ports
            ):
                raise ValueError("本机代理端口需在 1024–65535 之间且互不重复")
            ports.add(g["port"])
            if kind == "uvpn" and not re.fullmatch("[0-9a-fA-F]{64}", g["pin"]):
                raise ValueError("需要已核对的网关证书 SHA-256 指纹")
            if not g.get("secret"):
                raise ValueError("请填写自己的 VPN 密码")
        if not g["hosts"]:
            raise ValueError("至少填写一台服务器")
        ips = set()
        for h in g["hosts"]:
            addr = ipv4(h["ip"])
            if addr in ips:
                raise ValueError("同一环境下存在重复服务器")
            ips.add(addr)
            if not re.fullmatch(r"[\w.-]{1,48}", h["alias"]):
                raise ValueError("请检查 SSH 别名")
            if h.get("secret"):
                required(h["user"], "SSH 用户名")
    return groups


def groups():
    return validate(json.loads(CONFIG.read_text("utf-8-sig")))


def show():
    import webbrowser

    key = unseal((DATA / "access.dpapi").read_text("ascii"), "panel").decode()
    webbrowser.open(ORIGIN + "/#" + key)
