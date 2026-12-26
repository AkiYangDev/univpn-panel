"""Parse a bounded, read-only snapshot. Memory quantities use MiB."""

import re

COMMAND = """export LC_ALL=C
timeout 12s nice -n 15 npu-smi info 2>/dev/null || exit $?
printf '\\n__HOST__\\n'
awk '/^cpu / {print "cpu",$2,$3,$4,$5,$6,$7,$8,$9; exit}' /proc/stat
awk '/^MemTotal:|^MemAvailable:/ {print $1,$2}' /proc/meminfo
df -Pk / | awk 'NR==2 {print "root",$2,$3,$4}'
sleep 1
awk '/^cpu / {print "cpu",$2,$3,$4,$5,$6,$7,$8,$9; exit}' /proc/stat
"""


def host(text):
    result = {}
    values = {}
    cpu = []
    for line in text.splitlines():
        cols = line.split()
        if len(cols) < 2 or not all(c.isdecimal() and len(c) < 20 for c in cols[1:]):
            continue
        v = list(map(int, cols[1:]))
        if cols[0] == "cpu" and len(v) == 8:
            cpu.append((sum(v), v[3] + v[4]))
        if cols[0] == "root" and len(v) == 3:
            result["disk"] = [n // 1024 for n in v]
        if cols[0] in ("MemTotal:", "MemAvailable:"):
            values[cols[0]] = v[0]
    if len(values) == 2:
        total = values["MemTotal:"]
        result["ram"] = [(total - values["MemAvailable:"]) // 1024, total // 1024]
    if len(cpu) == 2:
        total = cpu[1][0] - cpu[0][0]
        idle = cpu[1][1] - cpu[0][1]
        if total > 0 and 0 <= idle <= total:
            result["cpu"] = round(100 * (total - idle) / total, 1)
    return result


def number(s):
    return float(s) if re.fullmatch(r"\d{1,6}(?:\.\d{1,4})?", s) else None


def devices(text, board):
    dual = board == "dual"
    records = [[] for _ in range(8)]
    header = None
    for line in text.splitlines():
        if "Process id" in line:
            break
        if not line.strip().startswith("|"):
            continue
        cols = [s.strip() for s in line.strip().strip("|").split("|")]
        if len(cols) < 3:
            continue
        match = re.fullmatch(r"(\d+)\s+Ascend910\S*", cols[0]) if dual else None
        if match or (not dual and cols[0].isdigit() and "950" in cols[1]):
            card = int(match[1] if match else cols[0])
            fields = " ".join(cols[2 if dual else 3 :]).split()
            watts = number(fields[0]) if fields else None
            temp = (
                number(fields[1])
                if len(fields) > 1 and "/" not in fields[1:3]
                else None
            )
            header = (card, watts, temp)
        elif header is not None:
            card, watts, temp = header
            header = None
            if card >= 8:
                continue
            fields = cols[-1].split()
            util = number(fields[0]) if fields else None
            pairs = re.findall(r"(\d+)\s*/\s*(\d+)", cols[-1])
            memory = None
            if pairs:
                used, total = map(int, pairs[-1])
                if 0 <= used <= total and total > 0:
                    memory = (used, total)
            records[card].append((util, watts, temp, memory))
    out = []
    for chips in records:
        m = {}
        if len(chips) == (2 if dual else 1):
            for index, key in enumerate(("util", "watts", "temp")):
                values = [c[index] for c in chips if c[index] is not None]
                if values:
                    m[key] = max(values)
            if all(c[3] for c in chips):
                m["used"], m["total"] = [sum(c[3][i] for c in chips) for i in range(2)]
                m["free"] = m["total"] - m["used"]
        out.append(m)
    return out


def add_sample(previous, result, stamp):
    frames = []
    if result.get("cards") and not result.get("error"):
        if previous and 0 <= stamp - previous["at"] <= 360:
            frames = [v for v in previous.get("frames", []) if stamp - v[0] <= 2160]
        free = [m.get("free") for m in result.get("devices", [])]
        frames.append((stamp, result["cards"], free))
    return dict(result, at=stamp, frames=frames[-45:])


def matching(row, minutes, minimum):
    if row.get("pending") or row.get("error"):
        return []
    frames = row.get("frames", [])
    if not frames:
        return (
            [i for i, c in enumerate(row.get("cards", "")) if c == "F"]
            if not minutes and not minimum
            else []
        )
    start = frames[-1][0] - minutes * 60
    if frames[0][0] > start:
        return []
    first = max(i for i, f in enumerate(frames) if f[0] <= start)
    return [
        i
        for i in range(8)
        if all(
            cards[i] == "F"
            and (
                not minimum
                or (
                    len(memory) > i
                    and memory[i] is not None
                    and memory[i] >= minimum * 1024
                )
            )
            for _, cards, memory in frames[first:]
        )
    ]
