"""For the family page: when the grid was there today, and when the schedule says it will be, today and tomorrow.

Lanes of spans in minutes from midnight. Actual comes from the collector's minute rows;
a hole in them is "unknown", never "off". Scheduled comes from the posts as outages.py recorded them, each
version counting only while it was the newest: an update leaves out the slots already past (12 Dec: the
13:52 post no longer had 09-11), so the last post alone would say that nothing had been due there.

    python3 timeline.py    # self-check
"""

import json
import sqlite3
from datetime import date, datetime, timedelta

from grid import ON_GRID_SQL

DAY = 24 * 60
HOLE = 300  # seconds without a row before the state counts as unknown; the collector stores one a minute


def minutes(hhmm: str) -> int:
    return int(hhmm[:-3]) * 60 + int(hhmm[-2:])


def merged(spans: list) -> list[tuple[int, int]]:
    out = []
    for a, b in sorted(s for s in spans if s[0] < s[1]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(b, out[-1][1]))
        else:
            out.append((a, b))
    return out


def scheduled_off(day: date, versions: list[dict], events: list[dict] = ()) -> list[tuple[int, int]] | None:
    """When the light was due to be off, by the post in force at each moment; None when nothing was posted."""
    midnight = datetime.combine(day, datetime.min.time())
    def at(stamp):
        return min(DAY, max(0, int((datetime.fromisoformat(stamp) - midnight).total_seconds() // 60)))
    versions = sorted(versions, key=lambda v: v["published"])
    known = [(at(e["start"]), at(e["stop"])) for e in events]  # emergency and planned works, from outages.json
    known = [s for s in known if s[0] < s[1]]
    if not versions and not known:
        return None
    since = [0] + [at(v["published"]) for v in versions[1:]] + [DAY]
    for v, start, stop in zip(versions, since, since[1:]):
        known += [(max(minutes(a), start), min(minutes(b), stop)) for a, b in v["windows"]]
    return merged(known)


def actual(rows, now: float) -> list[tuple[float, float, bool]]:
    """(start, end, on) stretches from (ts, on) rows; the holes between them are unknown."""
    out = []
    for ts, on in rows:
        if out and ts - out[-1][1] <= HOLE:
            out[-1][1] = ts
            if out[-1][2] == on:
                continue
        out.append([ts, ts, on])
    if out and now - out[-1][1] <= HOLE:
        out[-1][1] = now
    return [(a, b, bool(on)) for a, b, on in out]


def read_rows(db: sqlite3.Connection, since: float) -> list:
    return db.execute(f"SELECT ts, ({ON_GRID_SQL}) IS 1 FROM readings WHERE ts >= ? ORDER BY ts", (int(since),)).fetchall()


def clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def today(rows, posts: list[dict], events: list[dict], now: datetime) -> dict:
    """{"on", "off": what was, up to "end" (now); "due", "tomorrow": when it is to be off, None
    while there is no schedule for the day}."""
    midnight = datetime.combine(now.date(), datetime.min.time())
    def at(ts):
        return min(DAY, max(0, round((datetime.fromtimestamp(ts) - midnight).total_seconds() / 60)))
    def due(day):
        return scheduled_off(day, [p for p in posts if p["day"] == day.isoformat()], events)
    stretches = actual(rows, now.timestamp())
    on, off = (merged([(at(a), at(b)) for a, b, state in stretches if state is want]) for want in (True, False))
    return {"on": on, "off": off, "end": minutes(f"{now:%H:%M}"),
            "due": due(now.date()), "tomorrow": due(now.date() + timedelta(days=1))}



def load_posts(path) -> list[dict]:
    try:
        return [json.loads(line) for line in path.read_text().splitlines()]
    except (OSError, ValueError):
        return []


if __name__ == "__main__":
    day = date(2026, 12, 12)
    first = {"published": "2026-12-11T21:50:00", "windows": [["02:00", "04:00"], ["09:00", "11:00"], ["14:00", "17:00"]]}
    second = {"published": "2026-12-12T13:52:00", "windows": [["14:00", "18:00"], ["22:00", "24:00"]]}
    # the update drops the slots already past; they were still due
    assert scheduled_off(day, [second, first]) == [(120, 240), (540, 660), (840, 1080), (1320, 1440)]
    # an update that cancels a coming slot does cancel it
    assert scheduled_off(day, [first, dict(second, windows=[])]) == [(120, 240), (540, 660)]
    assert scheduled_off(day, []) is None and scheduled_off(day, [dict(first, windows=[])]) == []
    works = {"start": "2026-12-11T23:00:00", "stop": "2026-12-12T01:00:00"}
    assert scheduled_off(day, [], [works]) == [(0, 60)] and scheduled_off(date(2026, 12, 13), [], [works]) is None

    t = datetime(2026, 12, 12, 10).timestamp()
    rows = [(t, 1), (t + 60, 1), (t + 120, 0), (t + 180, 0), (t + 3600, 1)]
    assert actual(rows, t + 3660) == [(t, t + 120, True), (t + 120, t + 180, False), (t + 3600, t + 3660, True)]
    got = today(rows, [dict(first, day="2026-12-12"), {"day": "2026-12-13", "published": "2026-12-12T10:00:00", "windows": [["05:00", "08:00"]]}], [], datetime(2026, 12, 12, 11, 1))
    assert got["off"] == [(602, 603)] and got["end"] == 661 and got["due"] == [(120, 240), (540, 660), (840, 1020)], got
    assert got["tomorrow"] == [(300, 480)], got
    assert today([], [], [], datetime(2026, 12, 12, 11)) == {"on": [], "off": [], "end": 660, "due": None, "tomorrow": None}
    print("ok")
