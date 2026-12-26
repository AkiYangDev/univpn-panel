"""Interactive Windows console wrapper. Never cache authentication or replay a command."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os, subprocess, time, json, urllib.request, urllib.error
import profiles as cfg
import sshbridge


def status(key):
    group = next((x for x in sshbridge.entries(cfg.groups()) if x[-1] == key), None)
    if not group:
        raise ValueError("配置已更改，请重新打开终端")
    i, j, g, h, alias, _ = group
    token = cfg.unseal((cfg.DATA / "access.dpapi").read_text("ascii"), "panel").decode()
    req = urllib.request.Request(
        cfg.ORIGIN + "/state", b"{}", headers={"Origin": cfg.ORIGIN, "X-Panel": token}
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        req, timeout=4
    ) as r:
        data = json.load(r)
    node = data["nodes"][i]
    host = node["hosts"][j]
    if (
        node["gate"] != g["gateway"]
        or host["ip"] != h["ip"]
        or host.get("ssh") != alias
    ):
        raise ValueError("配置已更改，请重新打开终端")
    ready = (
        node["link"]
        and not node["busy"]
        and 0 <= data["clock"] - node["at"] <= 120
        and (host["ms"] or 0) > 0
    )
    return alias, ready, node["at"]


def command(alias, key, first):
    name = "vpn-" + key[:12]
    remote = (
        "tmux new-session -A -s " + name if first else "tmux attach-session -t " + name
    )
    return [
        str(Path(os.environ["SystemRoot"]) / "System32/OpenSSH/ssh.exe"),
        "-v",
        "-F",
        str(cfg.DATA / "ssh_config"),
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "ConnectTimeout=12",
        "-o",
        "NumberOfPasswordPrompts=1",
        "-tt",
        alias,
        remote,
    ]


def interactive(args):
    # Discard verbose diagnostics in memory. Only an authenticated session may reconnect.
    authenticated = False
    with subprocess.Popen(args, stderr=subprocess.PIPE) as child:
        for line in child.stderr:
            if line.startswith(
                (b"Authenticated to ", b"debug1: Authentication succeeded")
            ):
                authenticated = True
            elif not line.startswith(
                (
                    b"debug1:",
                    b"OpenSSH_for_Windows_",
                    b"Transferred:",
                    b"Bytes per second:",
                )
            ):
                sys.stderr.buffer.write(line)
                sys.stderr.buffer.flush()
        return child.wait(), authenticated


def read_status(key, read, sleep):
    # On wake the local panel can be briefly unavailable. Never retry SSH here.
    for attempt in range(4):
        try:
            return read(key)
        except urllib.error.HTTPError:
            raise
        except OSError:
            if attempt == 3:
                raise
            if not attempt:
                print("正在等待本机面板响应，按 Ctrl+C 停止。")
            sleep(3)


def run(key, read=status, launch=interactive, sleep=time.sleep, clock=time.time):
    first = True
    failures = 0
    while True:
        alias, ready, stamp = read_status(key, read, sleep)
        if not ready:
            print("等待 VPN 和 SSH 恢复，按 Ctrl+C 停止。")
            while not ready:
                sleep(5)
                alias, ready, stamp = read_status(key, read, sleep)
        start = clock()
        code, authenticated = launch(command(alias, key, first))
        if code not in (255, -1, 0xFFFFFFFF) or not authenticated:
            return code
        disconnected = clock()
        elapsed = disconnected - start
        _, online, last = read_status(key, read, sleep)
        failures = failures + 1 if elapsed < 90 else 1
        if failures > 3:
            return code
        first = False
        print("SSH 已中断。等待下一轮检测后接回 tmux，按 Ctrl+C 停止。")
        while online and last <= disconnected and clock() - last < 120:
            sleep(4)
            _, online, last = read_status(key, read, sleep)
        sleep(2)


if __name__ == "__main__":
    try:
        result = run(sys.argv[1])
        if result:
            input("连接已结束。请检查 SSH 认证、主机密钥和远端 tmux。按回车关闭。")
    except (OSError, ValueError, IndexError, KeyError):
        input("面板不可用或连接配置已变更，请从面板重新打开。按回车关闭。")
    except KeyboardInterrupt:
        pass
