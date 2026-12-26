"""Launch local clients; never send a password in argv or display client output."""

import os
import subprocess
import sys
import psutil
from pathlib import Path
import profiles as cfg


def client(g):
    path = Path(g["exe"])
    expected = cfg.BINARIES[g["kind"]]
    if (
        not path.is_absolute()
        or not path.is_file()
        or path.name.lower() not in expected
    ):
        raise RuntimeError("请检查本机客户端路径")
    return path


def credentials(g):
    client(g)
    try:
        return cfg.unseal(g["secret"], cfg.identity(g))
    except Exception:
        raise RuntimeError("请在本机配置中重新保存账号密码") from None


def ownership_path(g):
    return cfg.DATA / (
        "pid-" + cfg.digest([g["kind"], g["gateway"], g["port"]]) + ".json"
    )


def owned(g, pid):
    if not pid:
        return False
    try:
        p = psutil.Process(pid)
        if g["kind"] == "official":
            return p.name().lower() == "univpncs.exe"
        import json

        record = json.loads(ownership_path(g).read_text("utf8"))
        return record == [pid, p.create_time(), cfg.tunnel_key(g)] and Path(
            p.exe()
        ) == client(g)
    except (psutil.Error, RuntimeError, OSError, ValueError):
        return False


def spawn(g):
    path = client(g)
    secret = credentials(g)
    address = f"127.0.0.1:{g['port']}"
    if g["kind"] == "uvpn":
        profile = cfg.DATA / ("uvpn-" + cfg.tunnel_key(g) + ".json")
        cfg.save(
            profile,
            dict(
                gateway=g["gateway"],
                username=g["user"],
                listen=address,
                cert_sha256=g["pin"],
                allow_cidrs=[h["ip"] + "/32" for h in g["hosts"]],
            ),
        )
        cmd = [
            path,
            "connect",
            "-config",
            profile,
            "-password-stdin",
            "-otp-stdin",
            "-reconnect-attempts",
            "0",
        ]
        p = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=cfg.CWD_FLAGS,
        )
        p.stdin.write(secret + b"\n")
        p.stdin.flush()
    else:
        cmd = [
            path,
            "-gateway",
            g["gateway"],
            "-user",
            g["user"],
            "-transport",
            "tcp",
            "-socks",
            address,
            "-http",
            "",
        ]
        if g.get("ca"):
            cmd.extend(["-ca", g["ca"]])
        if g.get("server_name"):
            cmd.extend(["-sni", g["server_name"]])
        p = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=dict(os.environ, UNISPOKE_PASSWORD=secret.decode()),
            creationflags=cfg.CWD_FLAGS,
        )
    cfg.save(
        ownership_path(g),
        [p.pid, psutil.Process(p.pid).create_time(), cfg.tunnel_key(g)],
    )
    return p


def official(g, i, mode, revision):
    client(g)
    try:
        out = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                cfg.ROOT / "official.py",
                mode,
                str(i),
                revision,
            ],
            capture_output=True,
            timeout=18,
            creationflags=cfg.CWD_FLAGS,
        )
        lines = out.stdout.decode(errors="ignore").splitlines()
    except subprocess.TimeoutExpired as e:
        lines = (e.stdout or b"").decode(errors="ignore").splitlines()
    if "invoking" in lines:
        return "connecting"
    return lines[-1] if lines else "unavailable"
