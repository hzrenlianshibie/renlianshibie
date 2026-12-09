# -*- coding: utf-8 -*-
"""边界用例：跨天、时段边界、重复顺序、批量性能。

和 test_rules.py 分开：那边验"正常业务"，这边专挑容易出错的地方。
    py -3.13 tests/test_edge_cases.py
"""
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

import attendance_rules as R  # noqa: E402

D1 = "2026-11-25"
D2 = "2026-11-26"


def ts_of(day, hhmm):
    return int(datetime.strptime(f"{day} {hhmm}", "%Y-%m-%d %H:%M")
               .replace(tzinfo=R.CN).timestamp())


def fresh_db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE records (
            record_id   INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id   TEXT NOT NULL,
            event_id    TEXT NOT NULL UNIQUE,
            member_id   INTEGER NOT NULL,
            name        TEXT NOT NULL,
            ts          INTEGER NOT NULL,
            received_at INTEGER NOT NULL,
            similarity  REAL,
            mode        TEXT DEFAULT 'checkin',
            late_s      INTEGER
        );
    """)
    R.ensure_tables(c)
    return c


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def 跨天_白天上班干到凌晨下班():
    """09:00 上班、次日 00:30 才走 —— 这张下班卡要算前一天，否则天天漏卡。"""
    c = fresh_db()
    a = R.record(c, 1, "张三", ts_of(D1, "09:00"), 0.9)
    b = R.record(c, 1, "张三", ts_of(D2, "00:30"), 0.9)
    assert a["kind"] == "in", a
    assert b["work_date"] == D1, f"下班卡应归 {D1}，实际 {b['work_date']}"
    assert b["kind"] == "out", b
    assert b["status"] == "normal", b


@case
def 跨天_边界五点五十九():
    c = fresh_db()
    R.record(c, 1, "张三", ts_of(D1, "09:00"), 0.9)
    r = R.record(c, 1, "张三", ts_of(D2, "05:59"), 0.9)
    assert r["work_date"] == D1, r


@case
def 跨天_六点整不归前一天():
    c = fresh_db()
    R.record(c, 1, "张三", ts_of(D1, "18:00"), 0.9)
    r = R.record(c, 1, "张三", ts_of(D2, "06:00"), 0.9)
    # 06:00 已经不属于"凌晨"，按当天算；当天只有这一张，判异常或下班
    assert r["work_date"] == D2, r


@case
def 跨天_前一天没有上班卡就不挪():
    c = fresh_db()
    r = R.record(c, 1, "张三", ts_of(D2, "01:00"), 0.9)
    assert r["work_date"] == D2, f"前一天没上班卡，不该挪到 {r['work_date']}"


@case
def 跨天_前一天已经打过下班就不挪():
    c = fresh_db()
    R.record(c, 1, "张三", ts_of(D1, "09:00"), 0.9)
    R.record(c, 1, "张三", ts_of(D1, "18:00"), 0.9)
    r = R.record(c, 1, "张三", ts_of(D2, "01:00"), 0.9)
    assert r["work_date"] == D2, r


@case
def 上班卡不参与跨天归属():
    """凌晨 00:30 打的如果是"上班"（比如夜班刚上班），不该挪到前一天。"""
    c = fresh_db()
    R.set_shift(c, 2, "23:00", "07:00", 10, "2026-11-01")
    r = R.record(c, 2, "李四", ts_of(D1, "23:05"), 0.9)
    assert r["kind"] == "in", r
    r2 = R.record(c, 2, "李四", ts_of(D2, "00:20"), 0.9)
    assert r2["work_date"] == D1 and r2["kind"] == "out", r2


@case
def 同一天反复打下班取最晚():
    c = fresh_db()
    R.record(c, 1, "张三", ts_of(D1, "09:00"), 0.9)
    first = R.record(c, 1, "张三", ts_of(D1, "18:00"), 0.9)
    for t in ("18:30", "19:00", "19:30"):
        R.record(c, 1, "张三", ts_of(D1, t), 0.9)
    row = c.execute("SELECT ts FROM records WHERE record_id=?", (first["record_id"],)).fetchone()
    assert row["ts"] == ts_of(D1, "19:30"), "应取最晚"
    n = c.execute("SELECT COUNT(*) AS n FROM records WHERE kind='out'").fetchone()["n"]
    assert n == 1, f"下班卡应该只有一条，实际 {n}"


@case
def 批量查询性能_一千条():
    """一千条记录下汇总查询要在一秒内，否则页面会卡。"""
    c = fresh_db()
    rows = []
    for i in range(1000):
        day = f"2026-{1 + i // 300:02d}-{1 + i % 28:02d}"
        ts = ts_of(day, "09:00") + (i % 60) * 60
        rows.append(("cam-01", f"perf-{i}", 1, "张三", ts, ts, 0.9, "checkin", 0,
                     "in", day, "device"))
    c.executemany(
        "INSERT INTO records(device_id,event_id,member_id,name,ts,received_at,similarity,"
        "mode,late_s,kind,work_date,source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", rows)

    t0 = time.time()
    items = R.summary(c, "2026-01-01", "2026-12-31", 1)
    cost = (time.time() - t0) * 1000
    assert len(items) >= 28, f"汇总条数不对: {len(items)}"
    assert cost < 1000, f"汇总耗时 {cost:.0f} ms，超过 1 秒"


@case
def 补卡跨天也守规矩():
    """补卡时给凌晨时间，同样要归前一天。"""
    c = fresh_db()
    R.record(c, 1, "张三", ts_of(D1, "09:00"), 0.9)
    out = R.record(c, 1, "张三", ts_of(D2, "02:00"), None,
                   source="manual", operator="admin", reason="忘打卡")
    assert out["work_date"] == D1 and out["kind"] == "out", out


def main():
    failed = 0
    for fn in CASES:
        try:
            fn()
            print(f"PASS  {fn.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL  {fn.__name__}  ->  {e}")
        except Exception as e:
            failed += 1
            print(f"ERROR {fn.__name__}  ->  {type(e).__name__}: {e}")
    print("=" * 60)
    print(f"边界用例 {len(CASES)} 条，通过 {len(CASES) - failed}，失败 {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
