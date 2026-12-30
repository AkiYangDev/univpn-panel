"""Windows VPN monitor with opt-in inventory checks and a native tray."""

import os, sys, json, socket, time, threading, subprocess, secrets, re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from contextlib import nullcontext
from functools import partial

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from idle import BLOCKED, Inventory
import reliability as health
from login_guard import Monitor

import profiles as cfg
import clients
import metrics, coexist
import runtime, sshbridge, quality, tray, sqlite3
import psutil

DATA = cfg.DATA
DATA.mkdir(parents=True, exist_ok=True)
HOST = "127.0.0.1"
PORT = cfg.PORT
ORIGIN = cfg.ORIGIN
GROUPS = cfg.groups()
REVISION = cfg.digest(GROUPS)
inventory = Inventory(
    REVISION,
    {
        (i, j)
        for i, g in enumerate(GROUPS)
        for j, h in enumerate(g["hosts"])
        if h.get("user")
    },
)
IDS = range(len(GROUPS))
NAMES = [g["name"] for g in GROUPS]
GATES = [cfg.endpoint(g["gateway"]) for g in GROUPS]
SOCKS = [g.get("port") for g in GROUPS]
IPS = [[h["ip"] for h in g["hosts"]] for g in GROUPS]
ALIAS = [[h["alias"] for h in g["hosts"]] for g in GROUPS]


def kind(i):
    return GROUPS[i]["kind"]


lock = threading.RLock()
wake = threading.Event()
requests = set()
now = time.time
token = secrets.token_urlsafe(32)
interval = 60
checks = {}
quiet_until = 0
shared = False


def load(name, default):
    try:
        return json.loads((DATA / name).read_text("utf8"))
    except Exception:
        return default


def save(name, obj):
    tmp = DATA / (name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), "utf8")
    tmp.replace(DATA / name)


events = load("history.json", [])
# Reordering or editing profiles must never inherit another gateway's permissions.
saved = load("options.json", {})
keys = [cfg.tunnel_key(g) for g in GROUPS]


def rule(value):
    if type(value) == int:
        value = {"threshold": value}
    if not isinstance(value, dict):
        return None
    count, minutes, minimum = (
        value.get("threshold"),
        value.get("minutes", 0),
        value.get("minimum", 0),
    )
    if not all(type(x) == int for x in [count, minutes, minimum]):
        return None
    if (
        count not in range(9)
        or minutes not in (0, 5, 10, 15, 30)
        or minimum not in range(1025)
    ):
        return None
    return dict(threshold=count, minutes=minutes, minimum=minimum)


alert_due = {}
alerts = {
    k: rule(v)
    for k, v in load("alerts.json", {}).items()
    if k in keys and rule(v) and rule(v)["threshold"]
}
quality_path = DATA / "quality.db"
aliases = {}
settings = {
    "auto": [saved.get(k, {}).get("auto", False) for k in keys],
    "last": [saved.get(k, {}).get("last", 0) for k in keys],
    "recovery": {str(i): saved[k]["policy"] for i, k in enumerate(keys) if k in saved},
}


def persist():
    save(
        "options.json",
        {
            k: dict(
                auto=settings["auto"][i], last=settings["last"][i], policy=policy(i)
            )
            for i, k in enumerate(keys)
        },
    )


def log(i, msg):
    with lock:
        events.insert(
            0, dict(at=int(now()), title=NAMES[i] if i >= 0 else "面板", msg=msg)
        )
        del events[2000:]
        save("history.json", events)


def policy(i):
    return health.policy(settings, i)


def node(i):
    return dict(
        id=i,
        kind=kind(i),
        inventory=GROUPS[i]["board"] != "off",
        name=NAMES[i],
        gate="%s:%s" % GATES[i],
        port=SOCKS[i],
        auto=settings["auto"][i],
        phase="检查中",
        msg=policy(i)["reason"],
        at=0,
        fail=0,
        busy=False,
        link=False,
        active=0,
        otp=False,
        expiry=0,
        hosts=[dict(ip=h, alias=a, ms=None) for h, a in zip(IPS[i], ALIAS[i])],
    )


state = [node(i) for i in IDS]
monitor = Monitor(GROUPS)
login_enabled = False
scanning = False
pending = {}
stop_requested = threading.Event()


def tcp():
    return psutil.net_connections("tcp4")


def owner(i, links):
    return next(
        (
            c.pid
            for c in links
            if c.status == "LISTEN" and tuple(c.laddr) == (HOST, SOCKS[i])
        ),
        None,
    )


def active(i, links):
    return sum(
        1
        for c in links
        if c.status == "ESTABLISHED" and tuple(c.laddr) == (HOST, SOCKS[i])
    )


def bound(i, links):
    return [
        c.pid for c in links if c.status == "ESTABLISHED" and tuple(c.raddr) == GATES[i]
    ]


def owned(i, pid):
    return clients.owned(GROUPS[i], pid)


def safe_routes(i):
    idx = cfg.interface(GROUPS[i]["adapter"])
    return {ip for ip in IPS[i] if idx and cfg.best(ip) == idx}


def probe(ip, port):
    start = time.monotonic()
    try:
        with socket.create_connection(
            (HOST, port) if port else (ip, 22), timeout=4
        ) as s:
            with s.makefile("rb") as f:
                if port:
                    s.sendall(bytes([5, 1, 0]))
                    if f.read(2) != bytes([5, 0]):
                        return -1
                    s.sendall(
                        bytes([5, 1, 0, 1]) + socket.inet_aton(ip) + bytes([0, 22])
                    )
                    r = f.read(4)
                    if r[:2] != bytes([5, 0]):
                        return -1
                    f.read({1: 4, 4: 16}[r[3]] + 2)
                if f.readline(256).startswith(b"SSH-2.0-"):
                    return max(1, round((time.monotonic() - start) * 1000))
    except (OSError, KeyError, IndexError):
        pass
    return -1


def decision(link, ready, results):
    if not ready:
        return "链路异常" if link else "已断开"
    good = sum(m > 0 for m in results)
    return "全部可达" if good == len(results) else ("部分可达" if good else "SSH 超时")


def check(i, links, pool):
    pid = owner(i, links)
    connections = bound(i, links)
    if kind(i) == "official":
        linked = any(owned(i, p) for p in connections)
        allowed = safe_routes(i) if linked else set()
    else:
        listening = owned(i, pid)
        linked = listening and pid in connections
        allowed = set(IPS[i]) if listening else set()
    targets = [ip for ip in IPS[i] if ip in allowed]
    measured = dict(zip(targets, pool.map(partial(probe, port=SOCKS[i]), targets)))
    vals = [measured.get(ip) for ip in IPS[i]]
    # Some clients establish a gateway socket only on the first SOCKS request.
    # A successful SSH probe over the owned proxy also proves the path is live.
    if kind(i) != "official" and any(v and v > 0 for v in vals):
        linked = True
    phase = decision(linked, bool(targets), [v or -1 for v in vals])
    if (
        kind(i) == "official"
        and linked
        and len(targets) < len(IPS[i])
        and phase != "部分可达"
    ):
        phase = "链路异常"
    return phase, linked, vals, active(i, links)


def eligible(n, stamp):
    i = n["id"]
    return (
        n["auto"]
        and not n["busy"]
        and not n["otp"]
        and not n["active"]
        and n["fail"] >= 3
        and health.ready(policy(i), stamp, settings["last"][i])
        and not health.cooldown(policy(i), stamp, kind(i))
        and (kind(i) != "official" or not n["link"])
    )


def observe(i, phase, link, vals, users, scheduled, blocked=False):
    n = state[i]
    if n["busy"] or n["otp"]:
        return
    stamp = int(now())
    r = policy(i)
    good = sum(bool(v and v > 0) for v in vals)
    missing = tuple(j for j, v in enumerate(vals) if not v or v < 0)
    if n["phase"] != phase or (good and missing and n.get("missing") != missing):
        suffix = ""
        if good and missing:
            suffix = " · 未响应或跳过 " + "、".join(ALIAS[i][j] for j in missing)
        log(i, phase + " · " + str(good) + "/" + str(len(vals)) + suffix)
    n["missing"] = missing
    n.update(
        phase=phase,
        link=link,
        active=users,
        at=stamp,
        fail=0 if good else n["fail"] + int(scheduled),
    )
    for j, (h, v) in enumerate(zip(n["hosts"], vals)):
        if not link or not v or v < 0:
            inventory.invalidate((i, j))
            monitor.dirty.add((i, j))
        h["ms"] = v
    if scheduled or (good and r["since"]):
        try:
            quality.store(quality_path, keys[i], stamp, vals, r["since"])
        except sqlite3.Error:
            n["history_error"] = True
    restored = health.sample(r, stamp, good, scheduled)
    if restored:
        log(i, restored)
    n["msg"] = r["reason"]
    if kind(i) == "official" and link and phase == "链路异常":
        n["msg"] = "请检查 VPN 网卡与内网路由，已跳过不匹配的目标"
    if kind(i) == "official" and good and None in vals:
        n["msg"] = "部分主机未走 VPN 路由，已跳过检测"
    if not good and not r["hold"]:
        if blocked:
            n["msg"] = (
                "多个环境同时异常，保留现有连接"
                if shared
                else "网络变化或网关未就绪，暂缓自动登录"
            )
        elif i in checks and checks[i]:
            n["msg"] = "正在复检，暂时保留连接"
    if blocked or not scheduled or not n["auto"] or n["fail"] < 3:
        return
    # Never disconnect an official session or a proxy with live clients.
    problem = ""
    if kind(i) == "official" and link:
        problem = (
            "网关仍连接，TAP 路由或客户端归属异常"
            if phase == "链路异常"
            else "网关仍连接，整组 SSH 无响应，保留 UniVPN"
        )
    elif users:
        problem = "整组 SSH 无响应，保留正在使用的代理"
    if problem:
        n["msg"] = problem
        if not r["alert"]:
            r["alert"] = problem
            log(i, problem)
            notify(i, "health")
    elif r["hold"] and not r["alert"]:
        r["alert"] = r["hold"]
        log(i, "等待人工确认 · " + r["hold"])
        notify(i, "attention")
    elif eligible(n, now()):
        start(i, True)


def gateway_status(i):
    try:
        if not cfg.best(GATES[i][0]):
            return "无网关路由"
        with socket.create_connection(GATES[i], timeout=2):
            return "网关端口可达"
    except OSError:
        return "网关端口未响应"


def path_detail(i, links, result):
    _, linked, values, users = result
    if kind(i) == "official":
        info = "UniVPN 已连接" if linked else "未发现 UniVPN 网关连接"
        if linked:
            info += f"，路由匹配 {sum(v is not None for v in values)}/{len(values)}"
    else:
        pid = owner(i, links)
        ok, detail = clients.ownership(GROUPS[i], pid)
        info = f"端口 {SOCKS[i]} · {detail}"
        if ok:
            info += f"，活动连接 {users}"
            if pid in bound(i, links):
                info += "，网关 TCP 已建立"
    return info


def plan_check(i, down, t):
    if not down:
        checks.pop(i, None)
    elif i not in checks:
        checks[i] = [t + 6, t + 21]


def due_checks(t):
    ready = set()
    for i, times in checks.items():
        if times and times[0] <= t:
            ready.add(i)
            checks[i] = [x for x in times if x > t]
    return ready


def wifi_evidence():
    # Only correlate a recent disconnect event. Do not retain SSIDs or event contents.
    try:
        import win32evtlog as evt

        query = evt.EvtQuery(
            "Microsoft-Windows-WLAN-AutoConfig/Operational",
            evt.EvtQueryChannelPath | evt.EvtQueryReverseDirection,
            "*[System[EventID=8003 and TimeCreated[timediff(@SystemTime) <= 90000]]]",
        )
        return bool(evt.EvtNext(query, 1, 300))
    except Exception:
        return False


def network_guard(failed, paths, t):
    global quiet_until, shared
    simultaneous = len(failed) >= 2
    if simultaneous and not shared:
        quiet_until = max(quiet_until, t + 30)
        if wifi_evidence():
            log(-1, "Windows 在最近 90 秒内记录过 Wi-Fi 断开（WLAN 8003）")
        log(
            -1,
            "多个环境同时不可达 · 保留连接，优先复检网络 · "
            + "、".join(NAMES[i] for i in sorted(failed)),
        )
    if shared and not simultaneous:
        log(-1, "多环境同时不可达已解除，按单个环境继续检查")
    shared = simultaneous
    return {i for i in failed if t < quiet_until or paths.get(i) != "网关端口可达"}


def scan(ids=IDS, scheduled=True):
    global scanning
    with lock:
        if scanning:
            return
        scanning = True
        ids = [i for i in ids if not state[i]["busy"] and not state[i]["otp"]]
    try:
        links = tcp()
        results = {}
        with ThreadPoolExecutor(16) as pool, ThreadPoolExecutor(3) as group:
            jobs = {i: group.submit(check, i, links, pool) for i in ids}
            for i, job in jobs.items():
                try:
                    results[i] = job.result()
                except Exception as e:
                    with lock:
                        n = state[i]
                        if n["busy"] or n["otp"]:
                            continue
                        if n["phase"] != "检测异常":
                            log(i, "检测异常 · " + type(e).__name__)
                        checks.pop(i, None)
                        n.update(phase="检测异常", at=int(now()), fail=0, link=False)
                        for j, h in enumerate(n["hosts"]):
                            inventory.invalidate((i, j))
                            h["ms"] = None
            failed = {
                i for i, r in results.items() if not any(v and v > 0 for v in r[2])
            }
            jobs = {i: group.submit(gateway_status, i) for i in failed}
            paths = {i: job.result() for i, job in jobs.items()}
            details = {
                i: path_detail(i, links, results[i]) + " · " + paths[i] for i in failed
            }
        with lock:
            t = time.monotonic()
            # A manual check of one group cannot clear a shared failure.
            down = failed | {
                i for i in checks if i not in results and not state[i]["busy"]
            }
            blocked = network_guard(down, paths, t)
            for i, result in results.items():
                n = state[i]
                if n["busy"] or n["otp"]:
                    continue
                if shared and i in failed and result[1]:
                    blocked.add(i)
                plan_check(i, i in failed, t)
                detail = details.get(i, "")
                if detail and detail != n.get("detail"):
                    log(i, detail)
                n["detail"] = detail
                observe(i, *result, scheduled, blocked=i in blocked)
            persist()
    finally:
        with lock:
            scanning = False


def official(i, mode):
    return clients.official(GROUPS[i], i, mode, REVISION)


OFFICIAL = {
    "online": "UniVPN 显示在线，等待网关连接",
    "connecting": "已请求连接，请在 UniVPN 检查验证提示",
    "opened": "已打开 UniVPN",
    "dialog": "请在 UniVPN 处理弹窗或验证",
    "account": "请在 UniVPN 核对账号",
    "profile": "请在 UniVPN 选择与配置网关一致的连接",
    "unavailable": "UniVPN 界面未就绪",
}


class RetryLater(RuntimeError):
    pass


def clear_stale(i, auto=False):
    links = tcp()
    pid = owner(i, links)
    if not pid:
        if bound(i, links):
            raise RetryLater("已有网关连接，等待代理就绪")
        return
    if not owned(i, pid):
        reason = f"无法确认端口 {SOCKS[i]} 的监听进程 PID {pid} 归属"
        raise RuntimeError(reason + "，保留现有进程")
    p = psutil.Process(pid)
    if active(i, links):
        raise RetryLater("仍有活动连接，暂不重连")
    with ThreadPoolExecutor(4) as pool:
        if any(v > 0 for v in pool.map(partial(probe, port=SOCKS[i]), IPS[i])):
            raise RetryLater("SSH 已恢复，保留现有连接")
    time.sleep(0.6)
    links = tcp()
    if owner(i, links) != pid or active(i, links) or not owned(i, pid):
        raise RetryLater("连接状态变化，已保留原会话")
    if auto and (
        gateway_status(i) != "网关端口可达"
        or stop_requested.is_set()
        or time.monotonic() < quiet_until
    ):
        raise RetryLater("本机网络不稳定，保留代理")
    links = tcp()
    if owner(i, links) != pid or active(i, links) or not owned(i, pid):
        raise RetryLater("代理仍在使用或归属变化，已保留")
    if auto and (
        stop_requested.is_set()
        or time.monotonic() < quiet_until
        or (shared and pid in bound(i, links))
    ):
        raise RetryLater("网络或巡检状态变化，已保留连接")
    p.terminate()
    p.wait(5)
    time.sleep(1)


def stream(p, request, ready):
    # uvpn reserves the listener BEFORE login. READY is emitted after MFA and tunnel setup.
    tail = b""
    while b := p.stderr.read(1):
        tail = (tail + b.lower())[-120:]
        if tail.endswith((b"verification code:", b"requires the sms/email")):
            request.set()
        if tail.endswith(b"ready mixed socks5/http proxy "):
            ready.set()


def notify(i, kind="otp", detail=""):
    try:
        subprocess.Popen(
            [
                Path(os.environ["SystemRoot"])
                / "System32/WindowsPowerShell/v1.0/powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-File",
                ROOT / "notify.ps1",
                NAMES[i] + detail,
                kind,
            ],
            creationflags=cfg.CWD_FLAGS,
        )
    except OSError:
        pass


def before_login(i, auto):
    # Persist a guard *before* crossing into the client. A crash here must not
    # cause the supervisor to submit another login or request another code.
    with lock:
        r = policy(i)
        health.pause(r, "登录结果未确认，请检查客户端")
        health.count(r, int(now()), "auto" if auto else "manual")
        r["action"] = "尝试自动恢复" if auto else "尝试手动恢复"
        persist()


def wait_for_code(i, p):
    expiry = state[i]["expiry"]
    # Remind locally about this one challenge. No additional gateway requests.
    thresholds = [100, 60, 20]
    try:
        while p.poll() is None:
            with lock:
                remaining = expiry - int(now())
                if remaining <= 0 or not state[i]["otp"] or pending.get(i) is not p:
                    return
                if thresholds and remaining <= thresholds[0]:
                    while thresholds and remaining <= thresholds[0]:
                        thresholds.pop(0)
                    if not tray.otp_notice(NAMES[i], remaining):
                        notify(i, "otp", f" · 剩余 {remaining} 秒")
            time.sleep(0.25)
    finally:
        tray.clear_notice()


def connect(i, auto=False):
    if cfg.digest(cfg.groups()) != REVISION:
        raise RetryLater("配置已更新，等待重新加载")
    if kind(i) == "official" and bound(i, tcp()):
        raise RetryLater("网关仍连接，保留 UniVPN")
    try:
        with socket.create_connection(GATES[i], timeout=6):
            pass
    except OSError:
        return "network", "网关暂不可达"
    if auto and (stop_requested.is_set() or time.monotonic() < quiet_until):
        raise RetryLater("本机网络刚变化，稍后复检")
    if kind(i) == "official":
        if bound(i, tcp()):
            raise RetryLater("网关已恢复，保留 UniVPN")
        before_login(i, auto)
        result = official(i, "connect")
        if result in ("unavailable", "online"):
            return "retry", OFFICIAL[result]
        if result == "connecting":
            time.sleep(8)
            if bound(i, tcp()):
                return "verify", "网关已连接，正在验证 SSH"
        return "hold", OFFICIAL.get(result, "请在 UniVPN 检查登录状态")
    clients.credentials(GROUPS[i])
    if auto and time.monotonic() < quiet_until:
        raise RetryLater("本机网络刚变化，稍后复检")
    clear_stale(i, auto)
    if auto and (stop_requested.is_set() or time.monotonic() < quiet_until):
        raise RetryLater("网络状态已改变，稍后复检")
    before_login(i, auto)
    try:
        p = clients.spawn(GROUPS[i])
    except (FileNotFoundError, PermissionError) as e:
        raise RetryLater("客户端未能启动") from e
    request = threading.Event()
    ready = threading.Event()
    if kind(i) == "uvpn":
        threading.Thread(target=stream, args=(p, request, ready), daemon=True).start()
    sent = False
    deadline = now() + 35
    while now() < deadline:
        if p.poll() is not None:
            stage = "验证码提交后" if sent else "等待网关认证时"
            return "hold", f"{stage}客户端退出（退出码 {p.returncode}），请检查认证"
        if kind(i) != "uvpn" or ready.is_set():
            pid = owner(i, tcp())
            if pid == p.pid and owned(i, pid):
                return "verify", "隧道已建立，正在验证 SSH"
        if request.is_set() and not sent:
            with lock:
                pending[i] = p
                state[i].update(
                    otp=True, expiry=int(now() + 100), msg="等待短信或邮箱验证码"
                )
                health.count(policy(i), int(now()), "otp")
                persist()
                log(i, "等待二次验证")
            wait_for_code(i, p)
            with lock:
                pending.pop(i, None)
                if state[i]["otp"]:
                    if p.poll() is not None:
                        return "hold", "等待验证码时客户端已退出，请核对网关后手动恢复"
                    p.terminate()
                    return "hold", "验证码已超时，点「恢复连接」重新申请"
            sent = True
            deadline = now() + 25
        time.sleep(0.6)
    if kind(i) == "uvpn" and p.poll() is None and not ready.is_set():
        p.terminate()
    return "hold", "登录结果未确认，请检查网关或客户端"


def submit(i, code):
    with lock:
        if (
            not re.fullmatch("[0-9]{4,8}", code)
            or not state[i]["otp"]
            or i not in pending
            or pending[i].poll() is not None
            or now() >= state[i]["expiry"]
        ):
            return False
        try:
            pending[i].stdin.write((code + "\n").encode())
            pending[i].stdin.close()
        except OSError:
            return False
        state[i].update(otp=False, msg="验证码已提交")
        return True


def recover(i, auto=False):
    try:
        result, msg = connect(i, auto)
    except RetryLater as e:
        result, msg = "retry", str(e)
    except RuntimeError as e:
        result, msg = (
            "hold",
            str(e) if type(e) in (RuntimeError, RetryLater) else "请检查客户端",
        )
    except Exception as e:
        result = "hold" if policy(i)["hold"] else "retry"
        msg = "连接失败 · " + type(e).__name__
    with lock:
        if kind(i) == "uvpn":
            pending.pop(i, None)
        stamp = int(now())
        r = policy(i)
        if result == "hold":
            health.pause(r, msg)
            r["alert"] = msg
            notify(i, "attention")
        elif result == "verify":
            checks.pop(i, None)
            # An open port is not proof of SSH. No repeated SMS if probes fail.
            r["starts"] = (r.get("starts", []) + [stamp])[-2:]
            if kind(i) == "unispoke":
                r.update(next=stamp + 1800, hold="", reason="代理已启动，等待 SSH 恢复")
            else:
                health.pause(r, "已发起连接，若 SSH 持续失败请检查客户端")
        else:
            health.defer(r, stamp, msg, network=result == "network")
            if result == "network" and settings["last"][i]:
                r["next"] = int(settings["last"][i]) + 60
        state[i].update(
            busy=False,
            otp=False,
            msg=msg,
            fail=0 if result == "verify" else state[i]["fail"],
        )
        persist()
        log(i, msg)
        requests.add(i)
    wake.set()


def start(i, auto=False):
    with lock:
        n = state[i]
        if stop_requested.is_set() or (monitor.active and monitor.active[0] == i):
            return False
        if auto and (
            time.monotonic() < quiet_until
            or any(x["busy"] for x in state)
            or not eligible(n, now())
        ):
            return False
        if (
            n["busy"]
            or n["otp"]
            or n["phase"] not in ("已断开", "链路异常", "SSH 超时")
            or n["active"]
        ):
            return False
        if kind(i) == "uvpn" and any(
            kind(j) == "uvpn" and state[j]["busy"] for j in IDS if j != i
        ):
            return False
        if kind(i) == "official" and (
            n["link"]
            or any(
                kind(j) == "official" and (state[j]["busy"] or state[j]["link"])
                for j in IDS
                if j != i
            )
        ):
            return False
        if now() - settings["last"][i] < 60:
            return False
        settings["last"][i] = int(now())
        persist()
        n.update(busy=True, msg="正在恢复连接")
        log(i, "自动检查恢复条件" if auto else "手动恢复连接")
        threading.Thread(target=recover, args=(i, auto), daemon=True).start()
        return True


def snapshot():
    stamp = int(now())
    return [
        dict(
            n,
            hosts=[
                dict(h, ssh=aliases.get((i, j)), login=monitor.status((i, j), stamp))
                for j, h in enumerate(n["hosts"])
            ],
            recheck=max(0, int(checks[i][0] - time.monotonic() + 0.99))
            if checks.get(i)
            else 0,
            threshold=alerts.get(keys[i], {}).get("threshold", 0),
            watch=alerts.get(keys[i]),
            stats=health.summary(policy(i), stamp),
            since=policy(i)["since"],
            retry=max(policy(i)["next"], health.cooldown(policy(i), stamp, kind(i))),
            hold=bool(policy(i)["hold"]) and not n["busy"],
        )
        for i, n in enumerate(state)
    ]


def network_signature():
    stats = psutil.net_if_stats()
    return tuple(
        sorted(
            (name, a.address)
            for name, rows in psutil.net_if_addrs().items()
            if name in stats and stats[name].isup
            for a in rows
            if a.family == socket.AF_INET
            and not a.address.startswith(("127.", "169.254."))
        )
    )


def network_changed():
    global quiet_until
    with lock:
        t = time.monotonic()
        if t >= quiet_until:
            log(-1, "网络接口或出口变化，或系统刚唤醒 · 立即复检，30 秒内不自动登录")
        quiet_until = t + 30
        for i in IDS:
            if i in checks:
                checks[i] = [t + 6, t + 21]
        requests.update(IDS)
        wake.set()


def diagnose(i):
    if not network_signature():
        return "本机没有可用的 IPv4 地址，请检查 Wi-Fi 或网线"
    if not cfg.best(GATES[i][0]):
        return "本机没有到网关的路由，请检查网络连接"
    links = tcp()
    with lock:
        n = state[i]
        if n["otp"]:
            return "正在等待验证码。请先完成验证。"
        if n["busy"]:
            return "正在建立连接，请等待登录结束。"
        recent = now() - n["at"] < 120
        values = [h["ms"] for h in n["hosts"]]
    active_path = False
    pid = None
    if kind(i) == "official":
        if any(owned(i, p) for p in bound(i, links)):
            allowed = safe_routes(i)
            if len(allowed) != len(IPS[i]):
                return f"网关已连接，{len(IPS[i]) - len(allowed)} 台服务器没走指定网卡。请在本机配置中检查网卡"
            active_path = True
    else:
        pid = owner(i, links)
        if pid and not owned(i, pid):
            return (
                "代理端口占用 · "
                + clients.ownership(GROUPS[i], pid)[1]
                + "，已保留现有进程。"
            )
        if pid:
            active_path = True
    if active_path and recent:
        good = sum(bool(v and v > 0) for v in values)
        if good == len(values):
            info = (
                clients.ownership(GROUPS[i], pid)[1] + "。 "
                if kind(i) != "official"
                else ""
            )
            return info + "本轮所有服务器均返回了 SSH 标识，连接正常。"
        if good:
            return f"同组已有 {good} 台可达。优先检查其余机器的 22 端口、访问权限和 SSH 服务。"
    if active_path and kind(i) == "official":
        return "网关和路由正常。请检查内网访问权限和 SSH 服务。"
    if pid and pid in bound(i, links):
        return "代理与网关已有连接，但整组未收到 SSH 响应。请检查代理允许列表和内网访问权限。"
    try:
        with socket.create_connection(GATES[i], timeout=3):
            pass
    except OSError:
        return "本机有路由，但网关端口无法连接。请核对网络、网关地址和端口"
    if active_path:
        return "网关端口可达，代理正在监听但没有网关连接。请核对登录和认证状态。"
    return (
        "网关端口可达，请在 UniVPN 检查登录和验证提示"
        if kind(i) == "official"
        else "网关端口可达，本地代理未监听。请检查客户端路径和登录状态"
    )


def check_capacity(i, threshold, rows):
    settings = rule(threshold)
    for row in rows:
        if row["id"] != i or row.get("pending") or row.get("error"):
            continue
        ids = metrics.matching(row, settings["minutes"], settings["minimum"])
        if len(ids) >= settings["threshold"]:
            return row["ip"], len(ids)


def keep_access(stop):
    from types import SimpleNamespace

    app = SimpleNamespace(
        tcp=tcp,
        owned=owned,
        bound=bound,
        safe_routes=safe_routes,
        owner=owner,
        REVISION=REVISION,
        lock=lock,
        state=state,
        stop_requested=stop_requested,
        inventory=inventory,
        log=log,
    )
    next_sync = 0
    issue = None
    while not stop.wait(1.5):
        try:
            if stop_requested.is_set():
                return
            if cfg.digest(cfg.groups()) != REVISION:
                continue
            if time.monotonic() >= next_sync:
                next_sync = time.monotonic() + 30
                try:
                    mapping, changed = sshbridge.sync(GROUPS)
                    with lock:
                        aliases.update(mapping)
                    if changed:
                        log(-1, "已修复面板 SSH 配置")
                    links = tcp()
                    for i, g in enumerate(GROUPS):
                        if SOCKS[i]:
                            clients.remember_profile(g, owner(i, links))
                    if issue:
                        log(-1, "SSH 配置同步已恢复")
                    issue = None
                except (OSError, ValueError) as e:
                    if not issue:
                        log(
                            -1,
                            "SSH 配置未同步，请检查生成文件和写入权限 · "
                            + type(e).__name__,
                        )
                    issue = True
            with lock:
                if scanning or not login_enabled or time.monotonic() < quiet_until:
                    continue
                job = monitor.choose(state, inventory, int(now()), log)
            if job is not None:
                monitor.run(app, job)
        except Exception as exc:
            log(-1, "登录巡检异常 · " + type(exc).__name__)
            stop.wait(60)


def background(stop):
    previous = None
    last = now()
    while not stop.wait(4):
        try:
            current = (network_signature(), tuple(cfg.best(ip) for ip, _ in GATES))
            stamp = now()
            if previous is not None and (previous != current or stamp - last > 15):
                network_changed()
            previous = current
            last = stamp
            with lock:
                if inventory.busy or monitor.active or not alerts:
                    continue
                if cfg.digest(cfg.groups()) != REVISION:
                    continue
                for i, key in enumerate(keys):
                    threshold = alerts.get(key)
                    if not threshold:
                        continue
                    if not state[i]["link"] or state[i]["busy"]:
                        continue
                    if stamp >= alert_due.get(key, 0):
                        inventory.view(state, "watch", i)
                        alert_due[key] = stamp + 300
                    if inventory.busy:
                        break
                    rows = inventory.view(state, "poll", i)["rows"]
                    if any(r["id"] == i and r.get("error") in BLOCKED for r in rows):
                        del alerts[key]
                        save("alerts.json", alerts)
                        log(i, "SSH 认证或主机密钥异常，已停止空闲提醒")
                        notify(i, "attention")
                        continue
                    result = check_capacity(i, threshold, rows)
                    if result:
                        ip, free = result
                        del alerts[key]
                        save("alerts.json", alerts)
                        log(i, f"{ip} 有 {free} 张空闲卡，已结束本次提醒")
                        notify(i, "free", f" · {ip} · {free} 张")
        except Exception as exc:
            log(-1, "后台检查异常 · " + type(exc).__name__)
            stop.wait(30)


def tray_state():
    with lock:
        return snapshot()


def services(stop):
    threading.Thread(target=keep_access, args=(stop,), daemon=True).start()
    threading.Thread(target=background, args=(stop,), daemon=True).start()
    try:
        tray.run(show, tray_state, api, network_changed, stop)
    except Exception as e:
        log(-1, "托盘启动失败 · " + type(e).__name__)


def loop():
    due = 0
    while not stop_requested.is_set():
        with lock:
            wake.clear()
            t = time.monotonic()
            scheduled = t >= due
            quick = due_checks(t)
            targets = list(IDS) if scheduled else sorted(requests | quick)
            requests.clear()
            if scheduled:
                due = t + interval
        try:
            if targets:
                scan(targets, scheduled)
        except Exception as e:
            log(-1, "检查失败 · " + type(e).__name__)
        with lock:
            deadline = min([due] + [v[0] for v in checks.values() if v])
        wake.wait(max(0, deadline - time.monotonic()))


def api(action, body):
    if action == "stop":
        with lock:
            if inventory.busy or monitor.active or any(n["busy"] for n in state):
                return {"ok": False, "message": "正在查询或连接，请稍后重试"}
            stop_requested.set()
            return {"ok": True, "message": "已停止后台巡检，VPN 客户端独立运行"}
    if action == "configure":
        subprocess.Popen(
            runtime.command("configure"),
            creationflags=cfg.CWD_FLAGS,
        )
        return {"ok": True, "message": "正在打开本机配置…"}
    i = body.get("id")
    if action == "idle":
        if body.get("mode") not in ("view", "refresh", "poll", "monitor"):
            raise ValueError()
        with lock:
            if cfg.digest(cfg.groups()) != REVISION:
                raise ValueError()
            if monitor.active is not None:
                snapshot_rows = inventory.view(state, "poll", i)
                if snapshot_rows is not None:
                    snapshot_rows["busy"] = True
                    snapshot_rows["waiting_login"] = True
                return snapshot_rows
            return inventory.view(state, body.get("mode"), i)
    if action == "state":
        with lock:
            return dict(
                nodes=snapshot(),
                events=events[:100],
                scanning=scanning,
                clock=int(now()),
                interval=interval,
            )
    if action == "scan":
        if "id" in body and (type(i) is not int or i not in IDS):
            return {"ok": False, "message": "请选择有效的环境"}
        with lock:
            # A per-group scan may already be running. Coalesce the next requests.
            requests.update([i] if i is not None else IDS)
            wake.set()
            if scanning:
                return {"ok": True, "message": "本轮结束后会再次检测"}
        return {"ok": True}
    if type(i) != int or i not in IDS:
        return
    if action == "diagnose":
        text = diagnose(i)
        with lock:
            text += "\n\n最近一次 SSH 登录验证\n" + monitor.report(i, int(now()))
            if state[i].get("detail"):
                text += "\n最近一次异常检测 · " + state[i]["detail"]
        try:
            extra = coexist.report(GROUPS[i], set(SOCKS))
        except Exception:
            extra = "系统代理或网卡信息不可用，请检查 Windows 网络设置。"
        return {"ok": True, "message": text + "\n\n" + extra}
    if action == "quality":
        days = body.get("days")
        if days not in (1, 7) or type(days) != int:
            raise ValueError()
        return quality.history(quality_path, keys[i], int(now()), days)
    if action == "alert":
        selection = rule(body)
        if not selection:
            raise ValueError()
        threshold = selection["threshold"]
        with lock:
            if threshold and (
                not state[i]["inventory"]
                or not any(h["user"] for h in GROUPS[i]["hosts"])
            ):
                return {"ok": False, "message": "请先启用 NPU 查询并填写 SSH 用户名"}
            alert_due.pop(keys[i], None)
            if threshold:
                alerts[keys[i]] = selection
            else:
                alerts.pop(keys[i], None)
            save("alerts.json", alerts)
            return {
                "ok": True,
                "message": "已开启后台查询，命中一次后停止"
                if threshold
                else "已停止后台查询",
            }
    if action == "ssh":
        j = body.get("host")
        if (
            type(j) != int
            or (i, j) not in aliases
            or cfg.digest(cfg.groups()) != REVISION
        ):
            return {"ok": False, "message": "请核对 SSH 用户名及配置"}
        with lock:
            n = state[i]
            if (
                not n["link"]
                or n["busy"]
                or (n["hosts"][j]["ms"] or 0) <= 0
                or not 0 <= int(now()) - n["at"] <= 120
            ):
                return {"ok": False, "message": "SSH 尚未就绪，请立即检测"}
        try:
            if body.get("resume") is True:
                sshbridge.terminal(
                    aliases[i, j],
                    sshbridge.target_key(GROUPS[i], GROUPS[i]["hosts"][j]),
                )
            else:
                sshbridge.terminal(aliases[i, j])
        except (ValueError, OSError) as exc:
            return {
                "ok": False,
                "message": str(exc) if isinstance(exc, ValueError) else "无法启动 SSH",
            }
        return {"ok": True, "message": "已请求打开 SSH 终端"}
    if action == "toggle":
        with lock:
            settings["auto"][i] = state[i]["auto"] = not state[i]["auto"]
            state[i]["fail"] = 0
            persist()
            log(i, "已启用自动维护" if state[i]["auto"] else "已暂停自动维护，连接保留")
        return {"ok": True}
    if action == "connect":
        with lock:
            if start(i):
                return {"ok": True, "message": NAMES[i] + " 正在检查连接"}
            remaining = int(settings["last"][i]) + 60 - int(now())
            if state[i]["busy"] or state[i]["otp"]:
                reason = "请先完成本次登录"
            elif state[i]["active"]:
                reason = "代理仍在使用，已保留当前连接"
            elif remaining > 0:
                reason = f"请在 {remaining} 秒后重试"
            elif kind(i) == "official" and any(
                kind(j) == "official" and (n["link"] or n["busy"])
                for j, n in enumerate(state)
            ):
                reason = "UniVPN 正在使用，已保留当前连接"
            elif kind(i) == "uvpn" and any(
                kind(j) == "uvpn" and n["busy"] for j, n in enumerate(state)
            ):
                reason = "请等待另一个 uvpn 环境完成登录"
            else:
                reason = "连接状态已变化，请重新检测"
            return {"ok": False, "message": reason}
    if action == "otp":
        with lock:
            valid = kind(i) == "uvpn" and body.get("expiry") == state[i]["expiry"]
            if valid and submit(i, body.get("code", "")):
                return {"ok": True, "message": "验证码已提交，正在等待网关响应"}
            return {"ok": False, "message": "本次验证已结束，请检查连接状态"}
    if action == "open" and kind(i) == "official":
        return {
            "ok": True,
            "message": OFFICIAL.get(official(i, "open"), "请在 UniVPN 检查状态"),
        }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data, mime="application/json"):
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'",
        )
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        files = {
            "/": ("index.html", "text/html"),
            "/ui.js": ("ui.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
        }
        if self.headers.get("Host") != ORIGIN[7:] or self.path not in files:
            return self.reply(404, b"")
        name, mime = files[self.path]
        self.reply(200, (ROOT / name).read_bytes(), mime)

    def do_POST(self):
        if (
            self.headers.get("Host") != ORIGIN[7:]
            or self.headers.get("Origin") != ORIGIN
            or not secrets.compare_digest(self.headers.get("X-Panel", ""), token)
        ):
            return self.reply(403, b"{}")
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length < 512:
                raise ValueError()
            body = json.loads(self.rfile.read(length))
            with lock if self.path == "/state" else nullcontext():
                out = json.dumps(api(self.path[1:], body), ensure_ascii=False).encode()
        except Exception:
            return self.reply(400, b"{}")
        self.reply(200, out)


def show():
    cfg.show()


def main():
    global login_enabled
    import msvcrt

    singleton = open(DATA / "panel.lock", "a+b")
    try:
        msvcrt.locking(singleton.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        if "--silent" not in sys.argv:
            show()
        return
    if "--show" in sys.argv:
        # Desktop shortcut during a supervisor restart: release the panel lock
        # and wait for the supervised instance to own it before opening.
        singleton.close()
        for _ in range(25):
            time.sleep(0.25)
            with open(DATA / "panel.lock", "a+b") as test:
                try:
                    msvcrt.locking(test.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    time.sleep(0.25)
                    show()
                    return
        return
    srv = ThreadingHTTPServer((HOST, PORT), Handler, bind_and_activate=False)
    srv.allow_reuse_address = False
    srv.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    srv.server_bind()
    srv.server_activate()
    (DATA / "access.dpapi").write_text(cfg.seal(token.encode(), "panel"), "ascii")
    (DATA / "pid").write_text(str(os.getpid()))
    log(-1, "后台巡检已启动")
    try:
        aliases.update(sshbridge.generate(GROUPS))
    except (OSError, ValueError):
        log(-1, "生成 SSH 配置失败，请检查安装路径和写入权限")
    try:
        monitor.load(inventory)
        login_enabled = True
    except (OSError, ValueError, TypeError, KeyError):
        log(-1, "登录记录无法读取，已暂停自动登录验证")
    service_stop = threading.Event()
    service = threading.Thread(target=services, args=(service_stop,), daemon=True)
    service.start()
    scanner = threading.Thread(target=loop, daemon=True)
    scanner.start()
    checked = 0

    def check_worker():
        nonlocal checked
        if stop_requested.is_set():
            raise SystemExit(43)
        if time.monotonic() - checked > 2:
            checked = time.monotonic()
            if (
                not scanning
                and not inventory.busy
                and monitor.active is None
                and not any(n["busy"] for n in state)
            ):
                try:
                    changed = cfg.digest(cfg.groups()) != REVISION
                except Exception:
                    changed = False
                if changed:
                    log(-1, "配置已更新，正在重新载入")
                    raise SystemExit(42)
        if not scanner.is_alive():
            raise RuntimeError("巡检线程已退出")

    srv.service_actions = check_worker
    if "--silent" not in sys.argv:
        show()
    try:
        srv.serve_forever()
    finally:
        service_stop.set()
        service.join(timeout=1)
        srv.server_close()


if __name__ == "__main__":
    main()
