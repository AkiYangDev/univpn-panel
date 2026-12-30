"""Serial, low-rate login verification for maintained groups with saved credentials."""

import time
import profiles as cfg
from idle import BLOCKED
import ssh_access

PERIOD = 6 * 3600
DENY = (*BLOCKED, "登录配置异常")


class Monitor:
    def __init__(self, groups):
        self.file = cfg.DATA / "ssh-health.json"
        self.records = {}
        self.active = None
        self.had_failure = False
        self.groups = groups
        self.keys = {
            (i, j): cfg.digest([g["gateway"], h["ip"], h["user"], h.get("secret")])
            for i, g in enumerate(groups)
            for j, h in enumerate(g["hosts"])
            if g.get("verify_login") is True and h.get("secret") and h.get("user")
        }
        self.dirty = set()
        self.cursor = 0

    def load(self, inventory):
        import json

        if not self.file.exists():
            return
        rows = json.loads(self.file.read_text("utf8"))
        if not isinstance(rows, dict):
            raise ValueError("bad login status")
        for job, key in self.keys.items():
            rec = rows.get(key)
            if not rec:
                continue
            if (
                not isinstance(rec, dict)
                or not isinstance(rec.get("at"), int)
                or not isinstance(rec.get("result"), str)
            ):
                raise ValueError("bad login status")
            self.records[key] = rec
            if rec["result"] in BLOCKED:
                inventory.blocked[job] = dict(at=rec["at"], error=rec["result"])

    def record(self, job, result, stamp, elapsed=None):
        k = self.keys[job]
        prior = self.records.get(k, {}).get("result")
        self.records[k] = {"at": stamp, "result": result}
        if elapsed is not None:
            self.records[k]["elapsed"] = elapsed
        self.dirty.discard(job)
        cfg.save(self.file, self.records)
        return prior != result

    def status(self, job, stamp):
        if job not in self.keys:
            return None
        if self.active == job:
            return {"result": "验证中", "at": 0}
        r = self.records.get(self.keys[job], {})
        if r.get("result") in DENY:
            return r
        if job in self.dirty or not r or not 0 <= stamp - r["at"] < PERIOD:
            return {"result": "待验证", "at": 0}
        return r

    def due(self, job, stamp):
        r = self.records.get(self.keys[job])
        if not r:
            return True
        if r["result"] in DENY:
            return False
        return stamp - r["at"] >= (
            300 if job in self.dirty else PERIOD if r["result"] == "已验证" else 1800
        )

    @staticmethod
    def online(nodes, job, stamp):
        i, j = job
        n = nodes[i]
        return (
            n["auto"]
            and not n["busy"]
            and not n["otp"]
            and n["link"]
            and 0 <= stamp - n["at"] <= 120
            and (n["hosts"][j]["ms"] or 0) > 0
        )

    def choose(self, nodes, inventory, stamp, log):
        if inventory.busy or self.active or not self.keys:
            return
        jobs = list(self.keys)
        with inventory.lock:
            for offset in range(len(jobs)):
                idx = (self.cursor + offset) % len(jobs)
                job = jobs[idx]
                i, j = job
                if not self.online(nodes, job, stamp):
                    continue
                key = self.keys[job]
                r = self.records.get(key, {})
                blocked = inventory.blocked.get(job)
                sample = inventory.cache.get(job, {})
                if blocked:
                    if blocked["at"] > r.get("at", 0) and self.record(
                        job, blocked["error"], blocked["at"]
                    ):
                        log(
                            i,
                            self.groups[i]["hosts"][j]["alias"]
                            + " · SSH "
                            + blocked["error"]
                            + "，已暂停自动验证",
                        )
                    continue
                if sample.get("cards") and sample.get("at", 0) > r.get("at", 0):
                    self.record(job, "已验证", sample["at"])
                    continue
                if self.due(job, stamp):
                    self.had_failure = bool(r and r["result"] != "已验证")
                    self.active = job
                    self.cursor = idx + 1
                    return job

    def run(self, app, job):
        i, j = job
        g = self.groups[i]
        h = g["hosts"][j]
        try:
            links = app.tcp()
            if g["kind"] == "official":
                if not any(app.owned(i, p) for p in app.bound(i, links)) or h[
                    "ip"
                ] not in app.safe_routes(i):
                    return
            elif not app.owned(i, app.owner(i, links)):
                return
            if cfg.digest(cfg.groups()) != app.REVISION:
                return
            with app.lock:
                if (
                    not self.online(app.state, job, int(time.time()))
                    or app.stop_requested.is_set()
                ):
                    return
            started = time.monotonic()
            result = ssh_access.verify(g, h)
            elapsed = round(time.monotonic() - started, 2)
            stamp = int(time.time())
            with app.lock:
                if result not in DENY and (not self.online(app.state, job, stamp)):
                    return
                if result in BLOCKED:
                    with app.inventory.lock:
                        app.inventory.blocked[job] = {"error": result, "at": stamp}
                changed = self.record(job, result, stamp, elapsed)
                if changed and result != "已验证":
                    app.log(
                        i,
                        h["alias"]
                        + " · SSH "
                        + result
                        + ("，已暂停自动验证" if result in DENY else "，稍后复查"),
                    )
                elif changed and result == "已验证" and self.had_failure:
                    app.log(i, h["alias"] + " · SSH 登录已恢复")
        finally:
            with app.lock:
                self.active = None

    def report(self, i, stamp):
        if not self.groups[i].get("verify_login"):
            return "未开启。可在本机配置中勾选此环境的 SSH 登录验证。"
        lines = []
        for j, h in enumerate(self.groups[i]["hosts"]):
            r = self.status((i, j), stamp)
            if r is None:
                lines.append(h["alias"] + "　未保存 SSH 密码或用户名")
                continue
            at = time.strftime(" %H:%M", time.localtime(r["at"])) if r["at"] else ""
            elapsed = f" · {r['elapsed']} 秒" if "elapsed" in r else ""
            lines.append(h["alias"] + "　" + r["result"] + at + elapsed)
        return "\n".join(lines)
