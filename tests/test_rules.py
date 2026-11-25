# -*- coding: utf-8 -*-
"""规则层单元测试。不依赖 pytest，直接跑：

    py -3.13 tests/test_rules.py

每条用例都写清楚"输入什么、应该得到什么"，失败会指出是哪一条。
"""
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

import attendance_rules as R  # noqa: E402

DAY = "2026-11-25"


def ts_of(hhmm):
    return int(datetime.strptime(f"{DAY} {hhmm}", "%Y-%m-%d %H:%M")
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
def 正常上下班():
    c = fresh_db()
    r1 = R.record(c, 1, "张三", ts_of("08:55"), 0.9)
    r2 = R.record(c, 1, "张三", ts_of("18:05"), 0.9)
    assert r1["kind"] == "in", r1
    assert r1["status"] == "missing", r1          # 只有上班卡，先记漏卡
    assert r2["kind"] == "out", r2
    assert r2["status"] == "normal", r2           # 补齐之后转正常
    assert r2["late_min"] == 0, r2


@case
def 迟到按宽限算():
    c = fresh_db()
    r = R.record(c, 1, "张三", ts_of("09:20"), 0.9)
    assert r["kind"] == "in", r
    assert r["late_min"] == 10, r                 # 9:20 - 9:00 - 宽限10 = 10
    assert r["status"] == "missing", r


@case
def 迟到且打了下班卡():
    c = fresh_db()
    R.record(c, 1, "张三", ts_of("09:20"), 0.9)
    r = R.record(c, 1, "张三", ts_of("18:10"), 0.9)
    assert r["status"] == "late", r
    assert r["late_min"] == 10, r


@case
def 上班卡重复取最早():
    c = fresh_db()
    a = R.record(c, 1, "张三", ts_of("08:50"), 0.8)
    b = R.record(c, 1, "张三", ts_of("08:55"), 0.9)
    assert b["duplicate"] is True, b
    assert b["record_id"] == a["record_id"], (a, b)
    rows = c.execute("SELECT ts FROM records WHERE member_id=1 AND kind='in'").fetchall()
    assert len(rows) == 1 and rows[0]["ts"] == ts_of("08:50"), rows


@case
def 下班卡重复取最晚():
    c = fresh_db()
    R.record(c, 1, "张三", ts_of("09:00"), 0.9)
    a = R.record(c, 1, "张三", ts_of("18:00"), 0.9)
    b = R.record(c, 1, "张三", ts_of("19:00"), 0.9)
    assert b["duplicate"] is True, b
    assert b["record_id"] == a["record_id"], (a, b)
    row = c.execute("SELECT ts FROM records WHERE record_id=?", (a["record_id"],)).fetchone()
    assert row["ts"] == ts_of("19:00"), row


@case
def 窗口外的卡算异常():
    c = fresh_db()
    r = R.record(c, 1, "张三", ts_of("13:20"), 0.9)
    assert r["kind"] == "abnormal", r
    assert r["status"] == "abnormal", r


@case
def 早退():
    c = fresh_db()
    R.record(c, 1, "张三", ts_of("09:00"), 0.9)
    r = R.record(c, 1, "张三", ts_of("17:00"), 0.9)
    assert r["status"] == "early_leave", r


@case
def 自定义班次生效():
    c = fresh_db()
    R.set_shift(c, 2, "14:00", "22:00", 5, "2026-11-01")
    r = R.record(c, 2, "李四", ts_of("13:50"), 0.9)
    assert r["kind"] == "in", r
    assert r["shift"] == "custom", r
    r2 = R.record(c, 2, "李四", ts_of("22:10"), 0.9)
    assert r2["kind"] == "out", r2


@case
def 汇总时长():
    c = fresh_db()
    R.record(c, 1, "张三", ts_of("09:00"), 0.9)
    R.record(c, 1, "张三", ts_of("18:30"), 0.9)
    items = R.summary(c, DAY, DAY, 1)
    assert len(items) == 1, items
    it = items[0]
    assert it["duration_min"] == 570, it          # 9.5 小时
    assert it["missing"] == "none", it


@case
def 补卡必须填原因():
    c = fresh_db()
    try:
        R.record(c, 1, "张三", ts_of("09:00"), None, source="manual")
    except ValueError:
        return
    raise AssertionError("没填原因居然通过了")


@case
def 补卡能落库并带标记():
    c = fresh_db()
    r = R.record(c, 1, "张三", ts_of("09:05"), None, source="manual",
                 operator="admin", reason="忘带工牌")
    assert r["kind"] == "in", r
    row = c.execute("SELECT source, operator, reason FROM records WHERE record_id=?",
                    (r["record_id"],)).fetchone()
    assert row["source"] == "manual" and row["operator"] == "admin", dict(row)


@case
def 纠错提交后只登记不改数据():
    c = fresh_db()
    r = R.record(c, 1, "张三", ts_of("09:20"), 0.9)
    sub = R.submit_correction(c, r["record_id"], "09:05", "机器时间快了")
    assert sub["state"] == "pending", sub
    row = c.execute("SELECT ts FROM records WHERE record_id=?", (r["record_id"],)).fetchone()
    assert row["ts"] == ts_of("09:20"), "提交阶段不应该改记录"
    assert R.list_corrections(c, "pending")[0]["correction_id"] == sub["correction_id"]


@case
def 纠错同意后重算状态并留痕():
    c = fresh_db()
    r = R.record(c, 1, "张三", ts_of("09:20"), 0.9)
    R.record(c, 1, "张三", ts_of("18:05"), 0.9)
    sub = R.submit_correction(c, r["record_id"], "08:55", "机器快了 25 分钟")
    out = R.decide_correction(c, sub["correction_id"], "approve", "admin", note="核对监控")
    assert out["state"] == "approved", out

    row = c.execute("SELECT ts, kind, status, late_min, edited FROM records WHERE record_id=?",
                    (r["record_id"],)).fetchone()
    assert row["ts"] == ts_of("08:55"), dict(row)
    assert row["edited"] == 1, dict(row)
    assert row["status"] == "normal" and row["late_min"] == 0, dict(row)

    audit = c.execute("SELECT old_ts, new_ts, operator FROM record_audit").fetchall()
    assert len(audit) == 1, audit
    assert audit[0]["old_ts"] == ts_of("09:20") and audit[0]["new_ts"] == ts_of("08:55")


@case
def 纠错驳回不动记录():
    c = fresh_db()
    r = R.record(c, 1, "张三", ts_of("09:20"), 0.9)
    sub = R.submit_correction(c, r["record_id"], "09:05", "我觉得快了")
    out = R.decide_correction(c, sub["correction_id"], "reject", "admin", note="监控对不上")
    assert out["state"] == "rejected", out
    row = c.execute("SELECT ts, edited FROM records WHERE record_id=?", (r["record_id"],)).fetchone()
    assert row["ts"] == ts_of("09:20") and row["edited"] == 0, dict(row)


@case
def 同一条纠错不能处理两次():
    c = fresh_db()
    r = R.record(c, 1, "张三", ts_of("09:20"), 0.9)
    sub = R.submit_correction(c, r["record_id"], "09:05", "x")
    R.decide_correction(c, sub["correction_id"], "approve", "admin")
    try:
        R.decide_correction(c, sub["correction_id"], "approve", "admin")
    except ValueError:
        return
    raise AssertionError("同一条纠错被处理了两次")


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
    print(f"用例 {len(CASES)} 条，通过 {len(CASES) - failed}，失败 {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
