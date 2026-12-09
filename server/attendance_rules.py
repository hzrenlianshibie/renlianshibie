# -*- coding: utf-8 -*-
"""考勤规则层：把"认出是谁"变成"这条记录算什么"。

这是 B 线（服务端）唯一对外入口：A 线识别成功之后调用 record()，
由它判定上班/下班、迟到/早退/漏卡，并写库。

契约见 docs/api.md 第 9 节。这里只做判定和落库，不做识别、不校验人员是否存在。

时间一律按东八区（Asia/Shanghai）切天，不依赖机器本地时区。
"""
import sqlite3
import time
from datetime import datetime, timedelta, timezone

CN = timezone(timedelta(hours=8))

DEFAULT_START = "09:00"
DEFAULT_END = "18:00"
DEFAULT_GRACE = 10

# 判定窗：上下班时间前后各 120 分钟内的卡，才算得上上班/下班
WINDOW_MIN = 120


# ------------------------------------------------------------------ 表结构
def ensure_tables(c):
    """幂等地补表和补列，老库能直接升上来。"""
    c.executescript(
        """
        CREATE TABLE IF NOT EXISTS shifts (
            member_id      INTEGER NOT NULL,
            effective_from TEXT    NOT NULL,
            work_start     TEXT    NOT NULL DEFAULT '09:00',
            work_end       TEXT    NOT NULL DEFAULT '18:00',
            grace_min      INTEGER NOT NULL DEFAULT 10,
            PRIMARY KEY (member_id, effective_from)
        );
        CREATE TABLE IF NOT EXISTS corrections (
            correction_id INTEGER PRIMARY KEY AUTOINCREMENT,
            record_id     INTEGER NOT NULL,
            claimed_ts    INTEGER,
            reason        TEXT,
            state         TEXT NOT NULL DEFAULT 'pending',
            submitted_at  INTEGER NOT NULL,
            decided_at    INTEGER,
            operator      TEXT,
            note          TEXT
        );
        CREATE TABLE IF NOT EXISTS record_audit (
            audit_id   INTEGER PRIMARY KEY AUTOINCREMENT,
            record_id  INTEGER NOT NULL,
            old_ts     INTEGER,
            new_ts     INTEGER,
            old_kind   TEXT,
            new_kind   TEXT,
            operator   TEXT,
            note       TEXT,
            at         INTEGER NOT NULL
        );
        """
    )

    have = {r[1] for r in c.execute("PRAGMA table_info(records)").fetchall()}
    add = {
        "kind": "TEXT",
        "status": "TEXT",
        "work_date": "TEXT",
        "late_min": "INTEGER DEFAULT 0",
        "source": "TEXT DEFAULT 'device'",
        "edited": "INTEGER DEFAULT 0",
        "operator": "TEXT",
        "reason": "TEXT",
    }
    for col, typ in add.items():
        if col not in have:
            c.execute(f"ALTER TABLE records ADD COLUMN {col} {typ}")

    c.execute("CREATE INDEX IF NOT EXISTS idx_records_day ON records(member_id, work_date)")


# ------------------------------------------------------------------ 时间工具
def hhmm(ts):
    return datetime.fromtimestamp(ts, CN).strftime("%H:%M")


def work_date_of(ts):
    return datetime.fromtimestamp(ts, CN).strftime("%Y-%m-%d")


def to_minutes(text):
    h, m = text.split(":")
    return int(h) * 60 + int(m)


def minutes_since_start(ts, work_date):
    """ts 相对当天 00:00 的分钟数，方便做窗口比较。"""
    d0 = datetime.strptime(work_date, "%Y-%m-%d").replace(tzinfo=CN)
    return int((datetime.fromtimestamp(ts, CN) - d0).total_seconds() // 60)


# ------------------------------------------------------------------ 班次
def get_shift(c, member_id, work_date):
    """取生效中的班次；没配就用默认 09:00—18:00、宽限 10 分钟。"""
    row = c.execute(
        "SELECT work_start, work_end, grace_min FROM shifts"
        " WHERE member_id=? AND effective_from<=? ORDER BY effective_from DESC LIMIT 1",
        (member_id, work_date),
    ).fetchone()
    if row:
        return {"work_start": row["work_start"], "work_end": row["work_end"],
                "grace_min": row["grace_min"], "shift": "custom"}
    return {"work_start": DEFAULT_START, "work_end": DEFAULT_END,
            "grace_min": DEFAULT_GRACE, "shift": "default"}


def set_shift(c, member_id, work_start, work_end, grace_min, effective_from):
    c.execute(
        "INSERT INTO shifts(member_id,effective_from,work_start,work_end,grace_min)"
        " VALUES(?,?,?,?,?)"
        " ON CONFLICT(member_id,effective_from) DO UPDATE SET"
        " work_start=excluded.work_start, work_end=excluded.work_end, grace_min=excluded.grace_min",
        (member_id, effective_from, work_start, work_end, grace_min),
    )


# ------------------------------------------------------------------ 判定
def classify(ts, work_date, shift):
    """落在上班窗 → in；落在下班窗 → out；都不落 → abnormal。"""
    m = minutes_since_start(ts, work_date)
    start = to_minutes(shift["work_start"])
    end = to_minutes(shift["work_end"])

    d_in = abs(m - start)
    d_out = abs(m - end)

    if d_in <= WINDOW_MIN and d_in <= d_out:
        return "in"
    if d_out <= WINDOW_MIN:
        return "out"
    return "abnormal"


def day_state(c, member_id, work_date, shift):
    """按当天已有的 in/out 重新算状态，返回 (status, late_min, early_min, missing)。"""
    rows = c.execute(
        "SELECT kind, ts FROM records WHERE member_id=? AND work_date=? AND kind IN ('in','out')",
        (member_id, work_date),
    ).fetchall()
    in_ts = min((r["ts"] for r in rows if r["kind"] == "in"), default=None)
    out_ts = max((r["ts"] for r in rows if r["kind"] == "out"), default=None)

    start = to_minutes(shift["work_start"])
    end = to_minutes(shift["work_end"])
    grace = int(shift["grace_min"])

    late_min = 0
    early_min = 0
    missing = "none"

    if in_ts is None and out_ts is None:
        return "abnormal", 0, 0, "none"
    if in_ts is None:
        missing = "in"
    if out_ts is None:
        missing = "out"

    if in_ts is not None:
        late_min = max(0, minutes_since_start(in_ts, work_date) - start - grace)
    if out_ts is not None:
        early_min = max(0, end - minutes_since_start(out_ts, work_date))

    if missing != "none":
        status = "missing"
    elif late_min > 0:
        status = "late"
    elif early_min > 0:
        status = "early_leave"
    else:
        status = "normal"

    return status, late_min, early_min, missing


def prev_day(work_date):
    d = datetime.strptime(work_date, "%Y-%m-%d").replace(tzinfo=CN) - timedelta(days=1)
    return d.strftime("%Y-%m-%d")


def has_in_without_out(c, member_id, work_date):
    """这一天是不是"打了上班、还没打下班"。跨天归属要用它判断。"""
    rows = c.execute(
        "SELECT kind FROM records WHERE member_id=? AND work_date=? AND kind IN ('in','out')",
        (member_id, work_date),
    ).fetchall()
    kinds = {r["kind"] for r in rows}
    return "in" in kinds and "out" not in kinds


# ------------------------------------------------------------------ 对外入口
def record(c, member_id, name, ts, similarity=None, source="device",
           device_id="cam-01", operator=None, reason=None):
    """把一次识别结果变成一条考勤记录。**有副作用**：会写 records 表。

    返回可直接拼进 /recognize 的字段：
        {"record_id":12,"kind":"in","status":"normal","duplicate":false,
         "work_date":"2026-11-18","late_min":0,"shift":"default"}
    """
    if source == "manual" and not reason:
        raise ValueError("补卡必须填 reason")

    work_date = work_date_of(ts)
    shift = get_shift(c, member_id, work_date)
    kind = classify(ts, work_date, shift)

    # 跨天归属（契约 §9.1）：凌晨 00:00—06:00 的卡，如果前一天打了上班没打下班，
    # 这张卡算前一天的"下班"，否则夜班的人天天都是漏卡。
    if minutes_since_start(ts, work_date) < 6 * 60 and kind != "in":
        yday = prev_day(work_date)
        if has_in_without_out(c, member_id, yday):
            work_date = yday
            shift = get_shift(c, member_id, yday)
            kind = "out"

    existing = c.execute(
        "SELECT record_id, ts FROM records WHERE member_id=? AND work_date=? AND kind=?",
        (member_id, work_date, kind),
    ).fetchone() if kind in ("in", "out") else None

    duplicate = False
    if kind in ("in", "out") and existing:
        duplicate = True
        rid = int(existing["record_id"])
        # 上班取最早：已有记录就是最早的，不动
        # 下班取最晚：新的更晚，就把时间更新过去
        if kind == "out" and ts > existing["ts"]:
            c.execute("UPDATE records SET ts=?, received_at=?, similarity=? WHERE record_id=?",
                      (ts, ts, similarity, rid))
    else:
        cur = c.execute(
            "INSERT INTO records(device_id,event_id,member_id,name,ts,received_at,similarity,"
            "mode,late_s,kind,work_date,source,operator,reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (device_id, f"rec-{member_id}-{ts}-{kind}", member_id, name, ts, ts, similarity,
             "checkin", 0, kind, work_date, source, operator, reason),
        )
        rid = int(cur.lastrowid)

    status, late_min, _early, _missing = day_state(c, member_id, work_date, shift)

    # 当天所有有效记录的状态一起刷，保证 summary 和 records 对得上
    c.execute("UPDATE records SET status=?, late_min=? WHERE member_id=? AND work_date=?",
              (status, late_min, member_id, work_date))

    return {
        "record_id": rid,
        "kind": kind,
        "status": status,
        "duplicate": duplicate,
        "work_date": work_date,
        "late_min": late_min,
        "shift": shift["shift"],
    }


def summary(c, frm, to, member_id=None):
    """按天汇总：上下班时间、在岗时长、状态。"""
    sql = ("SELECT member_id, name, work_date,"
           " MIN(CASE WHEN kind='in'  THEN ts END) AS in_ts,"
           " MAX(CASE WHEN kind='out' THEN ts END) AS out_ts,"
           " MAX(status) AS status, MAX(late_min) AS late_min"
           " FROM records WHERE work_date>=? AND work_date<=?")
    args = [frm, to]
    if member_id:
        sql += " AND member_id=?"
        args.append(int(member_id))
    sql += " GROUP BY member_id, work_date ORDER BY work_date DESC, member_id"

    items = []
    for r in c.execute(sql, args).fetchall():
        in_ts, out_ts = r["in_ts"], r["out_ts"]
        duration = int((out_ts - in_ts) // 60) if in_ts and out_ts else None
        # 只有"有卡但缺一端"才算缺卡；整天只有异常卡的话，缺卡说不通
        if in_ts is None and out_ts is None:
            missing = "none"
        elif in_ts is None:
            missing = "in"
        elif out_ts is None:
            missing = "out"
        else:
            missing = "none"
        items.append({
            "member_id": r["member_id"],
            "name": r["name"],
            "work_date": r["work_date"],
            "in_time": hhmm(in_ts) if in_ts else None,
            "out_time": hhmm(out_ts) if out_ts else None,
            "duration_min": duration,
            "status": r["status"],
            "late_min": r["late_min"] or 0,
            "missing": missing,
        })
    return items


# ------------------------------------------------------------------ 纠错
def submit_correction(c, record_id, claimed_time, reason, submitted_by=None):
    """打卡人提交"这条时间不对"。只登记，不改数据，等管理员处理。"""
    rec = c.execute("SELECT record_id, work_date FROM records WHERE record_id=?",
                    (int(record_id),)).fetchone()
    if not rec:
        raise LookupError(f"没有这条记录：{record_id}")

    claimed_ts = None
    if claimed_time:
        try:
            claimed_ts = int(datetime.strptime(f"{rec['work_date']} {claimed_time}",
                                               "%Y-%m-%d %H:%M").replace(tzinfo=CN).timestamp())
        except ValueError:
            raise ValueError("claimed_time 格式应为 HH:MM")

    now = int(time.time())
    cur = c.execute(
        "INSERT INTO corrections(record_id,claimed_ts,reason,state,submitted_at)"
        " VALUES(?,?,?,'pending',?)",
        (int(record_id), claimed_ts, reason or "", now),
    )
    c.execute("UPDATE corrections SET note=? WHERE correction_id=?",
              (submitted_by, cur.lastrowid))
    return {"correction_id": int(cur.lastrowid), "state": "pending", "claimed_ts": claimed_ts}


def list_corrections(c, state=None):
    sql = ("SELECT c.correction_id, c.record_id, c.claimed_ts, c.reason, c.state,"
           " c.submitted_at, c.decided_at, c.operator, c.note,"
           " r.name, r.member_id, r.work_date, r.ts AS record_ts, r.kind"
           " FROM corrections c LEFT JOIN records r ON r.record_id = c.record_id")
    args = []
    if state:
        sql += " WHERE c.state=?"
        args.append(state)
    sql += " ORDER BY c.correction_id DESC"
    return [dict(r) for r in c.execute(sql, args).fetchall()]


def decide_correction(c, correction_id, action, operator, new_time=None, note=None):
    """管理员处理：approve 改时间并重算状态，reject 只标记。每次改动都写审计。"""
    if action not in ("approve", "reject"):
        raise ValueError("action 只能是 approve 或 reject")

    cor = c.execute("SELECT * FROM corrections WHERE correction_id=?",
                    (int(correction_id),)).fetchone()
    if not cor:
        raise LookupError(f"没有这条纠错：{correction_id}")
    if cor["state"] != "pending":
        raise ValueError(f"这条已经处理过了（{cor['state']}）")

    now = int(time.time())

    if action == "reject":
        c.execute("UPDATE corrections SET state='rejected', decided_at=?, operator=?, note=? "
                  "WHERE correction_id=?", (now, operator, note, int(correction_id)))
        return {"correction_id": int(correction_id), "state": "rejected"}

    rec = c.execute("SELECT record_id, member_id, ts, work_date, kind FROM records"
                    " WHERE record_id=?", (cor["record_id"],)).fetchone()
    if not rec:
        raise LookupError("记录已经不存在了")

    target_ts = cor["claimed_ts"]
    if new_time:
        target_ts = int(datetime.strptime(f"{rec['work_date']} {new_time}",
                                          "%Y-%m-%d %H:%M").replace(tzinfo=CN).timestamp())
    if target_ts is None:
        raise ValueError("approve 需要给 new_time 或提交时带 claimed_time")

    shift = get_shift(c, rec["member_id"], rec["work_date"])
    new_kind = classify(target_ts, rec["work_date"], shift)

    c.execute("UPDATE records SET ts=?, kind=?, edited=1 WHERE record_id=?",
              (target_ts, new_kind, rec["record_id"]))
    c.execute("INSERT INTO record_audit(record_id,old_ts,new_ts,old_kind,new_kind,operator,note,at)"
              " VALUES(?,?,?,?,?,?,?,?)",
              (rec["record_id"], rec["ts"], target_ts, rec["kind"], new_kind, operator, note, now))

    status, late_min, _e, _m = day_state(c, rec["member_id"], rec["work_date"], shift)
    c.execute("UPDATE records SET status=?, late_min=? WHERE member_id=? AND work_date=?",
              (status, late_min, rec["member_id"], rec["work_date"]))

    c.execute("UPDATE corrections SET state='approved', decided_at=?, operator=?, note=? "
              "WHERE correction_id=?", (now, operator, note, int(correction_id)))

    return {"correction_id": int(correction_id), "state": "approved",
            "record_id": rec["record_id"], "new_ts": target_ts,
            "kind": new_kind, "status": status}
