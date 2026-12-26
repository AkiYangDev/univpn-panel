"""Per-tunnel recovery state. Called under the panel lock, persisted with user options."""

from datetime import date, timedelta


def policy(settings, i):
    return settings.setdefault("recovery", {}).setdefault(
        str(i),
        {
            "next": 0,
            "tries": 0,
            "hold": "",
            "since": 0,
            "alert": "",
            "action": "",
            "days": {},
            "reason": "",
        },
    )


def count(r, stamp, key):
    day = date.fromtimestamp(stamp)
    days = r["days"]
    cutoff = (day - timedelta(days=29)).isoformat()
    for old in list(days):
        if old < cutoff:
            del days[old]
    row = days.setdefault(day.isoformat(), {})
    row[key] = row.get(key, 0) + 1


def summary(r, stamp):
    today = date.fromtimestamp(stamp)
    cutoff = (today - timedelta(days=6)).isoformat()
    rows = [v for d, v in r["days"].items() if cutoff <= d <= today.isoformat()]
    return {
        key: sum(row.get(key, 0) for row in rows)
        for key in ("samples", "down", "incidents", "restored", "auto", "manual", "otp")
    }


def sample(r, stamp, ok, scheduled):
    if scheduled:
        count(r, stamp, "samples")
        if not ok:
            count(r, stamp, "down")
            if not r["since"]:
                r["since"] = stamp
                count(r, stamp, "incidents")
    if ok:
        message = ""
        if r["since"]:
            count(r, stamp, "restored")
            seconds = max(0, stamp - r["since"])
            message = f"SSH 恢复 · 距首次整组不可达 {seconds} 秒 · {r['action'] or '面板未介入'}"
        r.update(since=0, next=0, tries=0, hold="", alert="", action="", reason="")
        return message


def defer(r, stamp, reason, network=False):
    # A TCP preflight does not submit credentials. Recheck on the next scheduled scan.
    if not network:
        r["tries"] += 1
    delay = 60 if network else (60, 120, 300, 600)[min(3, r["tries"] - 1)]
    r.update(next=stamp + delay, hold="", reason=reason)


def pause(r, reason):
    r.update(next=0, hold=reason, reason=reason)


def cooldown(r, stamp, kind):
    # Only count completed client starts, not failed preflight checks.
    recent = [t for t in r.get("starts", []) if stamp - 3600 < t <= stamp]
    if kind == "unispoke":
        return recent[-1] + 1800 if recent and recent[-1] + 1800 > stamp else 0
    return recent[-2] + 3600 if len(recent) >= 2 else 0


def ready(r, stamp, last):
    return not r["hold"] and stamp >= r["next"] and stamp - last >= 60
