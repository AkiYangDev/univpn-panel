"""In-memory NPU snapshot shared between tabs. Background polling requires an explicit watch."""

import json
import subprocess
import threading
import time

import runtime, metrics

TTL = 300
MIN_REFRESH = 60
LEASE = 8


class Inventory:
    def __init__(self, revision=None, configured=None):
        self.configured = configured
        self.dropped = set()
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
            self.until = max(
                self.until, time.monotonic() + (150 if mode == "watch" else LEASE)
            )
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
                        if mode in ("monitor", "watch") and old.get("error") in (
                            "认证失败",
                            "主机密钥变化",
                        ):
                            selected = False
                            row.update(old)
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
                self.busy = True
                self.jobs = set(order)
                threading.Thread(
                    target=self.collect, args=(order,), daemon=True
                ).start()
            return dict(
                busy=self.busy,
                clock=stamp,
                ttl=TTL,
                rows=[dict(r, pending=k in self.jobs) for k, r in rows],
            )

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
                    inflight.add(job)
                    proc.stdin.write((json.dumps(job) + "\n").encode())
                    proc.stdin.flush()
                if not inflight:
                    break
                key, result = json.loads(proc.stdout.readline())
                key = tuple(key)
                inflight.remove(key)
                with self.lock:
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
            if watchdog:
                watchdog.cancel()
            if proc and proc.poll() is None:
                proc.kill()
            if proc:
                proc.stdin.close()
                proc.stdout.close()
                proc.wait()
            with self.lock:
                self.busy = False
                self.jobs.clear()
                self.dropped.clear()
