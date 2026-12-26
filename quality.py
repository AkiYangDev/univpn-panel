"""Local history. Retain a week of measurements, keyed by tunnel without addresses."""

import sqlite3
from contextlib import closing


def store(path, key, stamp, values, since):
    ms = sorted(v for v in values if v and v > 0)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS probes (tunnel TEXT, stamp INTEGER, latency REAL, outage INTEGER, restored INTEGER, PRIMARY KEY(tunnel,stamp))"
        )
        db.execute(
            "DELETE FROM probes WHERE tunnel=? AND stamp<?", (key, stamp - 604800)
        )
        db.execute(
            "INSERT OR REPLACE INTO probes VALUES(?,?,?,?,?)",
            (
                key,
                stamp,
                sum(ms) / len(ms) if ms else None,
                int(not ms and not since),
                max(0, stamp - since) if ms and since else None,
            ),
        )


def history(path, key, now, days):
    length = days * 86400
    step = length // 24
    buckets = [
        dict(at=now - length + i * step, count=0, down=0, ms=None) for i in range(24)
    ]
    result = dict(buckets=buckets, incidents=0, restored=[])
    if not path.exists():
        return result
    with closing(sqlite3.connect(path)) as db:
        for slot, count, bad, ms, inc in db.execute(
            "SELECT (stamp-?)/?,count(*),count(*)-count(latency),avg(latency),sum(outage) FROM probes WHERE tunnel=? AND stamp>? AND stamp<=? GROUP BY 1",
            (now - length + 1, step, key, now - length, now),
        ):
            buckets[slot].update(
                count=count, down=bad, ms=round(ms, 1) if ms is not None else None
            )
            result["incidents"] += inc
        result["restored"] = [
            list(row)
            for row in db.execute(
                "SELECT stamp,restored FROM probes WHERE tunnel=? AND stamp>? AND stamp<=? AND restored IS NOT NULL ORDER BY stamp DESC LIMIT 30",
                (key, now - length, now),
            )
        ]
    return result
