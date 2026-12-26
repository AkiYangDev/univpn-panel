"""Short-lived, read-only SSH worker. No credentials or raw process tables in the result."""

import socket
import sys
import logging
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import panel
import paramiko

logging.getLogger("paramiko").setLevel(logging.CRITICAL)
from metrics import COMMAND, host, devices


def dial(ip, port):
    sock = socket.create_connection((panel.HOST, port), 6)
    try:
        with sock.makefile("rb") as stream:
            sock.sendall(bytes([5, 1, 0]))
            if stream.read(2) != bytes([5, 0]):
                raise ConnectionError
            sock.sendall(bytes([5, 1, 0, 1]) + socket.inet_aton(ip) + bytes([0, 22]))
            reply = stream.read(4)
            if reply[:2] != bytes([5, 0]) or reply[3] not in (1, 4):
                raise ConnectionError
            stream.read(6 if reply[3] == 1 else 18)
        return sock
    except Exception:
        sock.close()
        raise


def query(i, ip):
    if ip not in panel.IPS[i]:
        raise ValueError
    group = panel.GROUPS[i]
    (h,) = [host for host in group["hosts"] if host["ip"] == ip]
    known = Path.home() / ".ssh" / "known_hosts"
    if not h["user"]:
        raise LookupError()
    with paramiko.SSHClient() as client:
        if not known.exists():
            raise ValueError("key")
        client.load_host_keys(str(known))
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        if not client.get_host_keys().lookup(ip):
            raise ValueError("key")
        password = None
        if h.get("secret"):
            password = panel.cfg.unseal(
                h["secret"], panel.cfg.identity(group, h)
            ).decode()
        port = panel.SOCKS[i]
        with dial(ip, port) if port else socket.create_connection((ip, 22), 6) as sock:
            client.connect(
                ip,
                username=h["user"],
                password=password,
                sock=sock,
                allow_agent=password is None,
                look_for_keys=password is None,
                timeout=7,
                banner_timeout=7,
                auth_timeout=7,
            )
            _, out, err = client.exec_command(COMMAND, timeout=16)
            return read_snapshot(out)


def read_snapshot(out):
    data = out.read(65537)
    # A full SSH receive window can block recv_exit_status if more data is pending.
    if len(data) > 65536:
        raise ValueError("oversized output")
    code = out.channel.recv_exit_status()
    if code == 124:
        raise TimeoutError
    if code:
        raise RuntimeError
    return data.decode("utf-8", "replace")


import re


def parse(text, board):
    """One symbol per physical NPU. The dual layout reports two chips per board."""
    dual = board == "dual"
    cards = [[] for _ in range(8)]
    empty, occupied = set(), set()
    processes = False
    pending = None
    for raw in text.splitlines():
        if not raw.strip().startswith("|"):
            continue
        cols = [c.strip() for c in raw.strip().strip("|").split("|")]
        if "Process id" in raw:
            processes = True
            continue
        if processes:
            m = re.fullmatch(r"No running processes found in NPU (\d+)", cols[0])
            if m:
                empty.add(int(m[1]))
            elif len(cols) >= 3 and re.fullmatch(r"\d+(?:\s+\d+)?", cols[0]):
                occupied.add(int(cols[0].split()[0]))
            elif any(cols):
                raise ValueError("unknown process row")
            continue
        m = re.fullmatch(r"(\d+)\s+Ascend910\S*", cols[0]) if dual else None
        if m:
            pending = (int(m[1]), cols[1])
        elif not dual and len(cols) >= 4 and cols[0].isdigit() and "950" in cols[1]:
            pending = (int(cols[0]), cols[2])
        elif pending:
            card, health = pending
            pending = None
            chip = int(cols[0].split()[0]) if dual else 0
            if not 0 <= card < 8:
                raise ValueError("unexpected card")
            util = cols[-1].split()[0]
            cards[card].append((chip, health, util))
    if not processes or pending or not (empty | occupied).issubset(range(8)):
        raise ValueError("incomplete output")
    result = ""
    for num, metrics in enumerate(cards):
        if any(health != "OK" for _, health, _ in metrics):
            result += "!"
        elif num in occupied:
            result += "B"
        elif (
            sorted(c for c, _, _ in metrics) != ([0, 1] if dual else [0])
            or num not in empty
        ):
            result += "?"
        elif any(not util.isdigit() for _, _, util in metrics):
            result += "?"
        elif any(int(util) > 0 for _, _, util in metrics):
            result += "B"
        else:
            result += "F"
    return result


def sample(job):
    i, index = job
    ip = panel.IPS[i][index]
    try:
        links = panel.tcp()
        if panel.GROUPS[i]["board"] == "off":
            return {"error": "未启用 NPU 查询"}
        if panel.kind(i) == "official":
            if not any(
                panel.owned(i, p) for p in panel.bound(i, links)
            ) or ip not in panel.safe_routes(i):
                return {"error": "路由未就绪"}
        elif not panel.owned(i, panel.owner(i, links)):
            return {"error": "代理未就绪"}
        data = query(i, ip)
        table, _, system = data.partition("__HOST__")
        layout = panel.GROUPS[i]["board"]
        result = dict(host=host(system))
        try:
            result.update(cards=parse(table, layout), devices=devices(table, layout))
        except (ValueError, IndexError):
            result["error"] = "NPU 数据不完整"
        return result
    except paramiko.AuthenticationException:
        return {"error": "认证失败"}
    except paramiko.BadHostKeyException:
        return {"error": "主机密钥变化"}
    except LookupError:
        return {"error": "配置缺失"}
    except ValueError as e:
        return {"error": "未核对密钥" if str(e) == "key" else "输出不完整"}
    except TimeoutError:
        return {"error": "采集超时"}
    except RuntimeError:
        return {"error": "查询失败"}
    except Exception:
        return {"error": "SSH 异常"}


def main():
    # Parent grants at most two slots and stops feeding jobs when the view closes.
    import threading
    import queue

    done = queue.Queue()

    def read_input():
        for line in sys.stdin:
            done.put(json.loads(line))
        for _ in range(2):
            done.put(None)

    threading.Thread(target=read_input, daemon=True).start()
    output = threading.Lock()

    def run():
        while (job := done.get()) is not None:
            result = sample(job)
            with output:
                print(json.dumps([job, result]), flush=True)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: run(), range(2)))


if __name__ == "__main__":
    if sys.argv[1] == panel.REVISION:
        main()
