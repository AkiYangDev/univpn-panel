"""OpenSSH ProxyCommand. A saved profile selects the target and verified path."""

import sys, os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import socket, threading, re, subprocess
import profiles as cfg
import runtime


def target_key(g, h):
    return cfg.digest([cfg.tunnel_key(g), h["ip"], h.get("user", "")])


def entries(groups):
    seen = set()
    for i, g in enumerate(groups):
        for j, h in enumerate(g["hosts"]):
            key = target_key(g, h)
            name = h["alias"]
            if name == h["ip"] or not re.fullmatch(
                r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,47}", name
            ):
                name = "node-" + h["ip"].replace(".", "-")
            alias = "vpn-" + name
            if alias.lower() in seen:
                alias += "-" + key[:8]
            while alias.lower() in seen:
                alias += "-2"
            seen.add(alias.lower())
            yield i, j, g, h, alias, key


def proxy_command(key):
    cmd = runtime.command("sshbridge", key, console=True)
    parts = []
    for part in cmd:
        if any(c in part for c in '"%&|^<>!$`\r\n'):
            raise ValueError("安装路径中有 SSH 不支持的特殊字符")
        parts.append('"' + part.replace(chr(92), "/") + '"')
    return "    ProxyCommand " + " ".join(parts) + " %p"


def config(groups, extended=False):
    from collections import Counter

    data = list(entries(groups))
    reserved = {alias.lower() for _, _, _, _, alias, _ in data}
    count = Counter(
        name.lower() for _, _, _, h, _, _ in data for name in {h["ip"], h["alias"]}
    )
    lines = ["# Managed by Server VPN. Edit hosts in the local configuration."]
    aliases = {}
    for i, j, g, h, alias, key in data:
        user = h.get("user", "")
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]{0,119}", user):
            continue
        aliases[i, j] = alias
        names = [alias]
        for name in dict.fromkeys([h["ip"], h["alias"]]) if extended else ():
            if (
                (name == h["ip"] or not re.fullmatch(r"[0-9.]+", name))
                and name.lower() not in reserved
                and count[name.lower()] == 1
                and re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,47}", name)
            ):
                names.append(name)
        lines.extend(
            [
                "Host " + " ".join(names),
                "    HostName " + h["ip"],
                "    User " + user,
                "    Port 22",
                "    ConnectTimeout 15",
                "    ServerAliveInterval 30",
                "    ServerAliveCountMax 3",
                proxy_command(key),
                "",
            ]
        )
    if extended:
        # Never let an ambiguous short name or IP fall through to a direct connection.
        for name, n in sorted(count.items()):
            if (
                n > 1
                and name not in reserved
                and re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,47}", name)
            ):
                lines.extend(["Host " + name, proxy_command("ambiguous"), ""])
    return aliases, "\n".join(lines).encode("utf8")


def sync(groups):
    # Keep the file already included by existing users limited to vpn-* names.
    # Only the extra file explicitly selected by the user adds IP/short names.
    changed = False
    for name, extended in (("ssh_config", False), ("ssh_config_full", True)):
        path = cfg.DATA / name
        aliases, expected = config(groups, extended)
        if not path.exists() or path.read_bytes() != expected:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".new")
            tmp.write_bytes(expected)
            tmp.replace(path)
            changed = True
    return aliases, changed


def generate(groups):
    return sync(groups)[0]


def terminal(alias, session_key=None):
    ssh = Path(os.environ["SystemRoot"]) / "System32/OpenSSH/ssh.exe"
    if not ssh.is_file():
        raise ValueError("请在 Windows 可选功能中安装 OpenSSH 客户端")
    wt = Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WindowsApps/wt.exe"
    args = [str(ssh), "-F", str(cfg.DATA / "ssh_config"), alias]
    if session_key:
        args = runtime.command("session", session_key, console=True)
    if wt.is_file() and not any(";" in arg for arg in args):
        try:
            subprocess.Popen([str(wt), "new-tab", *args], creationflags=cfg.CWD_FLAGS)
            return
        except OSError:
            pass
    subprocess.Popen(args, creationflags=subprocess.CREATE_NEW_CONSOLE)


def relay(sock, source, dest):
    def send():
        try:
            while data := os.read(source.fileno(), 65536):
                sock.sendall(data)
        except OSError:
            pass
        finally:
            try:
                sock.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    threading.Thread(target=send, daemon=True).start()
    while data := sock.recv(65536):
        dest.write(data)
        dest.flush()


def bridge(key):
    import msvcrt

    msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
    msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    import panel
    from ssh_access import dial

    i, j, g, h, _, _ = next(x for x in entries(panel.GROUPS) if x[-1] == key)
    links = panel.tcp()
    ip = h["ip"]
    if g["kind"] == "official":
        if not any(
            panel.owned(i, p) for p in panel.bound(i, links)
        ) or ip not in panel.safe_routes(i):
            raise OSError
        sock = socket.create_connection((ip, 22), 6)
    else:
        if not panel.owned(i, panel.owner(i, links)):
            raise OSError
        sock = dial(ip, g["port"])
    with sock:
        sock.settimeout(None)
        relay(sock, sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    try:
        if sys.argv[1] == "ambiguous":
            sys.exit("Server VPN: ambiguous address or name. Use a unique vpn- alias.")
        if len(sys.argv) > 2 and sys.argv[2] != "22":
            raise ValueError("SSH port mismatch")
        bridge(sys.argv[1])
    except Exception:
        sys.exit("Server VPN: check profile, VPN route and proxy ownership.")
