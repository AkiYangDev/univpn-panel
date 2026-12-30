"""Launch local clients; never send a password in argv or display client output."""

import os
import subprocess
import psutil
from pathlib import Path
import profiles as cfg
import runtime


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


def remember_profile(g, pid):
    # Preserve proof of a verified running client across edits to the host list.
    import json

    if not pid or not owned(g, pid):
        return
    path = ownership_path(g)
    record = json.loads(path.read_text("utf8"))
    if record[2] != cfg.tunnel_key(g):
        return
    stamp = path.with_suffix(".scope")
    expected = dict(owner=record, scope=scope_key(g))
    if not stamp.exists() or json.loads(stamp.read_text("utf8")) != expected:
        # Do not race the client's own atomic pid-file replacement.
        tmp = stamp.with_suffix(".scope-new")
        tmp.write_text(json.dumps(expected), "utf8")
        tmp.replace(stamp)


def scope_key(g):
    return cfg.digest([cfg.identity(g), g.get("port"), g.get("adapter")])


def same_client(g, record, path):
    import json

    try:
        stamp = json.loads(path.with_suffix(".scope").read_text("utf8"))
        return stamp == dict(owner=record, scope=scope_key(g))
    except (OSError, ValueError, TypeError):
        return False


def ownership(g, pid):
    if not pid:
        return False, "本地代理未监听"
    try:
        p = psutil.Process(pid)
        if g["kind"] == "official":
            return (
                (True, "UniVPN")
                if p.name().lower() == "univpncs.exe"
                else (False, "非 UniVPN 客户端")
            )
        import json

        if Path(p.exe()) != client(g):
            return False, f"端口由其他程序占用（PID {pid}）"
        record = json.loads(ownership_path(g).read_text("utf8"))
        if (
            not isinstance(record, list)
            or len(record) != 3
            or type(record[0]) is not int
            or record[0] <= 0
        ):
            return False, "代理启动记录无效"
        owner, created, profile = record
        if profile != cfg.tunnel_key(g) and not same_client(
            g, record, ownership_path(g)
        ):
            return False, "现有代理与当前网关配置不一致"
        if owner == pid:
            if p.create_time() != created:
                return False, "监听进程启动时间不匹配"
            return True, f"本机代理 PID {pid}"
        return False, f"代理 PID 与启动记录不符（监听 {pid}，记录 {owner}）"
    except psutil.NoSuchProcess:
        return False, "代理已退出"
    except (psutil.AccessDenied, PermissionError):
        return False, "无权核对代理进程"
    except FileNotFoundError:
        return False, "找不到原代理启动记录"
    except (
        psutil.Error,
        RuntimeError,
        OSError,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
    ):
        return False, "代理进程或启动记录无法核对"


def owned(g, pid):
    return ownership(g, pid)[0]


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
            runtime.command("official", mode, str(i), revision, console=True),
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
