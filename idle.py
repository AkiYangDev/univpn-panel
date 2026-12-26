"""In-memory NPU snapshot shared between tabs. Background polling requires an explicit watch."""

from contextlib import suppress
import json
import subprocess
import threading
import time

import runtime, metrics

TTL = 300
MIN_REFRESH = 60
LEASE = 8
BLOCKED = ("认证失败", "主机密钥变化", "未核对密钥")


class Inventory:
    def __init__(self, revision=None, configured=None):
        self.configured = configured
        self.dropped = set()
        self.blocked = {}
        self.revision = revision
        self.cache = {}
        self.jobs = set()
        self.until = 0
        self.busy = False
        self.lock = threading.Lock()

    def invalidate(self, job):
        with self.lock:
            self.cache.pop(job, None)
            if job in self.jobs:
                self.dropped.add(job)

    def view(self, nodes, mode, group=None):
        if (
            mode not in ("view", "refresh", "poll", "watch", "monitor")
            or group is not None
            and (type(group) is not int or group not in range(len(nodes)))
        ):
            return None
        stamp = int(time.time())
        with self.lock:
            # A reminder poll must never renew work from a closed browser tab.
            if mode != "watch" and not (mode == "poll" and group is not None):
                self.until = max(self.until, time.monotonic() + LEASE)
            order = []
            rows = []
            for i, n in enumerate(nodes):
                if not n.get("inventory", True):
                    continue
                for j, h in enumerate(n["hosts"]):
                    job = (i, j)
                    old = self.cache.get(job, {})
                    age = stamp - old.get("at", 0)
                    valid = 0 <= age < TTL
                    online = (
                        n["at"] > stamp - 150
                        and not n["busy"]
                        and n["link"]
                        and (h["ms"] or 0) > 0
                    )
                    row = dict(ip=h["ip"], alias=h["alias"], id=i)
                    if not online:
                        self.cache.pop(job, None)
                        if job in self.jobs:
                            self.dropped.add(job)
                    if self.configured is not None and job not in self.configured:
                        row["error"] = "缺 SSH 用户名"
                    elif not online:
                        row["error"] = "等待检测" if not n["at"] else "SSH 未就绪"
                    else:
                        if valid:
                            row.update(old)
                        elif old:
                            row["error"] = "已过期"
                        else:
                            row["error"] = "未采集"
                        selected = group is None or i == group
                        blocked = self.blocked.get(job)
                        if blocked:
                            # A network outage clears samples, not the authentication cooldown.
                            selected = (
                                selected
                                and mode == "refresh"
                                and stamp - blocked["at"] >= MIN_REFRESH
                            )
                            row.update(blocked)
                        if selected and (
                            not valid
                            or mode in ("refresh", "watch", "monitor")
                            and age >= MIN_REFRESH
                        ):
                            order.append(job)
                    rows.append((job, row))
            if not self.busy and mode != "poll" and order:
                # Interleave environments so small groups do not wait behind larger ones.
                order.sort(key=lambda job: job[1])
                if mode == "watch":
                    self.until = time.monotonic() + 150
                self.busy = True
                self.jobs = set(order)
                try:
                    threading.Thread(
                        target=self.collect, args=(order,), daemon=True
                    ).start()
                except RuntimeError:
                    self._reset()
                    raise
            return dict(
                busy=self.busy,
                clock=stamp,
                ttl=TTL,
                rows=[dict(r, pending=k in self.jobs) for k, r in rows],
            )

    def _reset(self):
        # Caller holds self.lock.
        self.until = 0
        self.busy = False
        self.jobs.clear()
        self.dropped.clear()

    def collect(self, order):
        proc = watchdog = None
        try:
            proc = subprocess.Popen(
                runtime.command("idle_worker", self.revision, console=True),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW
                | subprocess.BELOW_NORMAL_PRIORITY_CLASS,
            )
            watchdog = threading.Timer(150, proc.kill)
            watchdog.start()
            inflight = set()
            todo = iter(order)
            while True:
                while len(inflight) < 2 and time.monotonic() < self.until:
                    job = next(todo, None)
                    if job is None:
                        break
                    with self.lock:
                        if job in self.dropped:
                            continue
                    inflight.add(job)
                    proc.stdin.write((json.dumps(job) + "\n").encode())
                    proc.stdin.flush()
                if not inflight:
                    break
                key, result = json.loads(proc.stdout.readline())
                key = tuple(key)
                inflight.remove(key)
                with self.lock:
                    if result.get("error") in BLOCKED:
                        self.blocked[key] = dict(
                            error=result["error"], at=int(time.time())
                        )
                    elif result.get("cards"):
                        self.blocked.pop(key, None)
                    if key not in self.dropped:
                        self.cache[key] = metrics.add_sample(
                            self.cache.get(key), result, int(time.time())
                        )
                    self.jobs.remove(key)
            proc.stdin.close()
            proc.wait(timeout=4)
        except Exception:
            with self.lock:
                for key in self.jobs - self.dropped:
                    self.cache[key] = dict(error="采集器异常", at=int(time.time()))
        finally:
            try:
                if watchdog:
                    watchdog.cancel()
                if proc is not None:
                    with suppress(OSError):
                        if proc.poll() is None:
                            proc.kill()
                    for stream in (proc.stdin, proc.stdout):
                        with suppress(OSError):
                            stream.close()
                    with suppress(OSError, subprocess.TimeoutExpired):
                        proc.wait(timeout=4)
            finally:
                with self.lock:
                    self._reset()
