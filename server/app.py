#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""人脸考勤机 v0 服务端。

三张表（members / records / events）+ 六个接口 + 一个查询页。
契约见 docs/api.md，字段只加不改。

启动：
    py -3.13 -m uvicorn server.app:app --host 0.0.0.0 --port 8000
或：
    py -3.13 server/app.py
"""
import hashlib
import json
import os
import uuid
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response

try:
    from . import recognizer as recog   # uvicorn server.app:app
    from . import attendance_rules as rules
except ImportError:
    import recognizer as recog          # python server/app.py
    import attendance_rules as rules

BASE = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("ATT_DB") or (BASE / "attendance.db"))  # 契约测试用环境变量指向临时库
DEVICES_PATH = BASE / "devices.json"
CN = timezone(timedelta(hours=8))  # 一律按东八区算，不依赖机器本地时区

app = FastAPI(title="人脸考勤机 v0", docs_url="/docs")


# ------------------------------------------------------------------ 存储
def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS members (
                member_id       INTEGER PRIMARY KEY,
                name            TEXT NOT NULL,
                enrolled_at     INTEGER,
                feature_version TEXT,
                created_at      INTEGER
            );
            CREATE TABLE IF NOT EXISTS records (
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
            CREATE INDEX IF NOT EXISTS idx_records_ts ON records(ts);
            CREATE INDEX IF NOT EXISTS idx_records_member ON records(member_id);
            CREATE TABLE IF NOT EXISTS events (
                event_id    TEXT PRIMARY KEY,
                device_id   TEXT NOT NULL,
                ts          INTEGER NOT NULL,
                type        TEXT NOT NULL,
                similarity  REAL,
                reason      TEXT,
                received_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS devices (
                device_id  TEXT PRIMARY KEY,
                last_seen  INTEGER,
                uptime_s   INTEGER,
                free_heap  INTEGER,
                rssi       INTEGER,
                queue_depth INTEGER,
                success_rate_1h REAL,
                fw_version TEXT
            );
            """
        )
        rules.ensure_tables(c)


def ok(data=None):
    return JSONResponse({"code": 0, "data": data or {}})


def bad(code, msg):
    return JSONResponse({"code": code, "msg": msg})


def need(body, *fields):
    missing = [f for f in fields if body.get(f) in (None, "")]
    return missing


# ------------------------------------------------------------------ 鉴权
def check_sign(request: Request, device_id: str, ts: int) -> bool:
    """devices.json 不存在时视为开发模式，不校验。"""
    if not DEVICES_PATH.exists():
        return True
    try:
        secrets = json.loads(DEVICES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return True
    secret = secrets.get(device_id)
    if not secret:
        return False
    want = hashlib.md5(f"{device_id}{secret}{ts}".encode()).hexdigest()
    return request.headers.get("x-sign") == want


init_db()


# ------------------------------------------------------------------ 写入
@app.post("/api/v1/attendance")
async def attendance(request: Request, body: dict = Body(...)):
    miss = need(body, "device_id", "event_id", "member_id", "name", "ts")
    if miss:
        return bad(1001, f"缺字段 {miss}")
    if not check_sign(request, body["device_id"], int(body["ts"])):
        return bad(1003, "签名错误")

    now = int(time.time())
    try:
        with conn() as c:
            c.execute(
                "INSERT INTO records(device_id,event_id,member_id,name,ts,received_at,similarity,mode,late_s)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (body["device_id"], body["event_id"], int(body["member_id"]), body["name"],
                 int(body["ts"]), now, float(body.get("similarity") or 0),
                 body.get("mode", "checkin"), now - int(body["ts"])),
            )
            rid = c.execute("SELECT last_insert_rowid() AS r").fetchone()["r"]
    except sqlite3.IntegrityError:
        row = conn().execute("SELECT record_id FROM records WHERE event_id=?",
                             (body["event_id"],)).fetchone()
        return ok({"record_id": row["record_id"] if row else None, "duplicate": True})
    return ok({"record_id": rid, "duplicate": False})


@app.post("/api/v1/event")
async def event(request: Request, body: dict = Body(...)):
    miss = need(body, "device_id", "event_id", "ts", "type")
    if miss:
        return bad(1001, f"缺字段 {miss}")
    if not check_sign(request, body["device_id"], int(body["ts"])):
        return bad(1003, "签名错误")
    now = int(time.time())
    try:
        with conn() as c:
            c.execute(
                "INSERT INTO events(event_id,device_id,ts,type,similarity,reason,received_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (body["event_id"], body["device_id"], int(body["ts"]), body["type"],
                 body.get("similarity"), body.get("reason"), now),
            )
    except sqlite3.IntegrityError:
        return ok({"duplicate": True})
    return ok({"duplicate": False})


@app.post("/api/v1/members")
async def members(body: dict = Body(...)):
    miss = need(body, "member_id", "name")
    if miss:
        return bad(1001, f"缺字段 {miss}")
    with conn() as c:
        c.execute(
            "INSERT INTO members(member_id,name,enrolled_at,feature_version,created_at)"
            " VALUES(?,?,?,?,?)"
            " ON CONFLICT(member_id) DO UPDATE SET name=excluded.name,"
            " enrolled_at=excluded.enrolled_at, feature_version=excluded.feature_version",
            (int(body["member_id"]), body["name"], body.get("enrolled_at"),
             body.get("feature_version"), int(time.time())),
        )
    return ok({"member_id": int(body["member_id"])})


@app.get("/api/v1/members")
async def list_members(name: str = None):
    """人员列表；带 name 参数时按姓名模糊查，用户端用它把姓名换成工号。"""
    sql = "SELECT member_id,name,enrolled_at,created_at FROM members"
    args = []
    if name:
        sql += " WHERE name LIKE ?"
        args.append(f"%{name}%")
    sql += " ORDER BY member_id"
    items = [dict(r) for r in conn().execute(sql, args).fetchall()]
    return ok({"items": items, "count": len(items)})


@app.post("/api/v1/heartbeat")
async def heartbeat(body: dict = Body(...)):
    if need(body, "device_id"):
        return bad(1001, "缺 device_id")
    with conn() as c:
        c.execute(
            "INSERT INTO devices(device_id,last_seen,uptime_s,free_heap,rssi,queue_depth,success_rate_1h,fw_version)"
            " VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET"
            " last_seen=excluded.last_seen, uptime_s=excluded.uptime_s, free_heap=excluded.free_heap,"
            " rssi=excluded.rssi, queue_depth=excluded.queue_depth,"
            " success_rate_1h=excluded.success_rate_1h, fw_version=excluded.fw_version",
            (body["device_id"], int(time.time()), body.get("uptime_s"), body.get("free_heap"),
             body.get("rssi"), body.get("queue_depth"), body.get("success_rate_1h"),
             body.get("fw_version")),
        )
    return ok()


# ------------------------------------------------------------------ 识别
def ensure_member(name: str) -> int:
    """演示用：库里没有这个姓名就自动建一个工号。正式版应由管理员先建人。"""
    c = conn()
    row = c.execute("SELECT member_id FROM members WHERE name=?", (name,)).fetchone()
    if row:
        return int(row["member_id"])
    nxt = int(c.execute("SELECT COALESCE(MAX(member_id),0)+1 AS n FROM members").fetchone()["n"])
    now = int(time.time())
    with conn() as c2:
        c2.execute("INSERT INTO members(member_id,name,enrolled_at,feature_version,created_at)"
                   " VALUES(?,?,?,?,?)", (nxt, name, now, "sface-local", now))
    return nxt


@app.post("/api/v1/recognize")
async def recognize(image: UploadFile = File(...), device_id: str = Form("cam-01")):
    """设备只发一张图，服务端负责识别并记账。

    时间以服务端为准：v3 砍掉了设备端时钟，设备不再上报 ts。
    """
    data = await image.read()
    if not data:
        return bad(1001, "图片为空")

    # 调试用：SAVE_FRAMES=1 时把收到的图存下来，用来判断"是没脸还是图坏了"。
    # 正式环境不要开，一帧 30 KB，开一天能写满盘。
    if os.environ.get("SAVE_FRAMES") == "1":
        try:
            dbg = BASE.parent / "outputs" / "debug"
            dbg.mkdir(parents=True, exist_ok=True)
            keep = sorted(dbg.glob("frame_*.jpg"))
            for old in keep[:-20]:          # 只留最近 20 张
                old.unlink(missing_ok=True)
            (dbg / f"frame_{int(time.time()*1000)}.jpg").write_bytes(data)
        except Exception as e:
            print(f"[debug] 存图失败: {e}")

    t0 = time.time()
    try:
        r = recog.recognize(data)
    except Exception as e:
        return bad(1005, f"识别后端出错：{type(e).__name__}: {e}")
    elapsed = int((time.time() - t0) * 1000)
    now = int(time.time())

    if not r.get("name"):
        reason = r.get("reason")
        etype = {"no_match": "low_similarity", "too_far": "too_far"}.get(reason, "no_face")
        with conn() as c:
            c.execute("INSERT OR IGNORE INTO events(event_id,device_id,ts,type,similarity,reason,received_at)"
                      " VALUES(?,?,?,?,?,?,?)",
                      (str(uuid.uuid4()), device_id, now, etype,
                       r.get("similarity"), reason, now))
        return ok({"name": None, "reason": reason, "similarity": r.get("similarity"),
                   "face_w": r.get("face_w"), "elapsed_ms": elapsed, "backend": r.get("backend")})

    mid = ensure_member(r["name"])
    with conn() as c:
        # 规则层：判定上班/下班、迟到/早退/漏卡，并写库（契约 v3 §9）
        fields = rules.record(c, member_id=mid, name=r["name"], ts=now,
                              similarity=r["similarity"], device_id=device_id)

    return ok({"name": r["name"], "member_id": mid, "similarity": r["similarity"],
               "elapsed_ms": elapsed, "backend": r.get("backend"), **fields})


@app.post("/api/v1/enroll")
async def enroll(image: UploadFile = File(...), name: str = Form(...)):
    """用户端注册：传一张脸照 + 姓名，直接进本地脸库。

    正式版应该由管理员审核，现在先做通。注册成功后立刻能打卡。
    """
    name = name.strip()
    if not name:
        return bad(1001, "姓名不能为空")
    data = await image.read()
    if not data:
        return bad(1001, "图片为空")

    try:
        good, msg = recog.enroll(data, name)
    except Exception as e:
        return bad(1005, f"注册出错：{type(e).__name__}: {e}")
    if not good:
        return bad(1001, msg)

    mid = ensure_member(name)
    return ok({"name": name, "member_id": mid, "msg": msg})


# ------------------------------------------------------------------ 查询
def day_range(frm: str | None, to: str | None):
    """日期字符串按东八区换算成 ts 区间，左闭右开。"""
    def parse(s):
        return int(datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=CN).timestamp())
    lo = parse(frm) if frm else 0
    hi = parse(to) + 86400 if to else 4102444800
    return lo, hi


def query_records(frm, to, member_id, limit=200):
    """返回 (匹配总数, 本页记录)。total 是符合条件的全量条数，不是本页条数。"""
    lo, hi = day_range(frm, to)
    where = " WHERE ts >= ? AND ts < ?"
    cond = [lo, hi]
    if member_id:
        where += " AND member_id = ?"
        cond.append(int(member_id))

    c = conn()
    total = c.execute("SELECT COUNT(*) AS n FROM records" + where, cond).fetchone()["n"]
    sql = ("SELECT record_id,member_id,name,ts,received_at,similarity,mode,late_s,"
           "kind,status,source,work_date,late_min,edited FROM records"
           + where + " ORDER BY ts DESC LIMIT ?")
    rows = [dict(r) for r in c.execute(sql, cond + [int(limit)]).fetchall()]
    for r in rows:
        r["edited"] = bool(r.get("edited"))
    return total, rows


@app.get("/api/v1/records")
async def records(frm: str = Query(None, alias="from"), to: str = None, member_id: int = None, limit: int = 200):
    total, rows = query_records(frm, to, member_id, limit)
    return ok({"total": total, "items": rows, "returned": len(rows)})


# ------------------------------------------------------------------ 考勤规则（v3）
@app.get("/api/v1/shifts")
async def get_shifts(member_id: int = None):
    c = conn()
    sql = "SELECT member_id,effective_from,work_start,work_end,grace_min FROM shifts"
    args = []
    if member_id:
        sql += " WHERE member_id=?"
        args.append(int(member_id))
    sql += " ORDER BY effective_from DESC"
    items = [dict(r) for r in c.execute(sql, args).fetchall()]
    return ok({"items": items, "count": len(items)})


@app.post("/api/v1/shifts")
async def post_shifts(body: dict = Body(...)):
    items = body.get("items") or [body]
    if not isinstance(items, list) or not items:
        return bad(1001, "items 必须是非空数组")
    if len(items) > 200:
        return bad(1001, "一次最多导入 200 条")

    saved = 0
    defaulted = 0
    with conn() as c:
        for it in items:
            miss = need(it, "member_id", "work_start", "work_end", "effective_from")
            if miss:
                return bad(1001, "缺字段: " + ",".join(miss))
            rules.set_shift(c, int(it["member_id"]), it["work_start"], it["work_end"],
                            int(it.get("grace_min", rules.DEFAULT_GRACE)), it["effective_from"])
            saved += 1
            defaulted += 1 if not it.get("grace_min") else 0
    return ok({"saved": saved})


@app.get("/api/v1/summary")
async def get_summary(frm: str = Query(None, alias="from"), to: str = None, member_id: int = None):
    if not frm or not to:
        frm = to = datetime.now(CN).strftime("%Y-%m-%d")
    items = rules.summary(conn(), frm, to, member_id)
    return ok({"items": items, "count": len(items)})


@app.post("/api/v1/records/manual")
async def manual_record(body: dict = Body(...)):
    """后台补卡。必须填原因，落库时 source=manual（契约 §9.3）。"""
    miss = need(body, "member_id", "work_date", "time", "kind", "reason", "operator")
    if miss:
        return bad(1001, "缺字段: " + ",".join(miss))
    if body["kind"] not in ("in", "out"):
        return bad(1001, "kind 只能是 in 或 out")

    try:
        ts = int(datetime.strptime(f"{body['work_date']} {body['time']}", "%Y-%m-%d %H:%M")
                 .replace(tzinfo=CN).timestamp())
    except ValueError:
        return bad(1001, "work_date 或 time 格式不对")

    c = conn()
    row = c.execute("SELECT name FROM members WHERE member_id=?", (int(body["member_id"]),)).fetchone()
    if not row:
        return bad(1001, f"没有这个工号：{body['member_id']}")

    try:
        fields = rules.record(c, member_id=int(body["member_id"]), name=row["name"], ts=ts,
                              similarity=None, source="manual", device_id="manual",
                              operator=body["operator"], reason=body["reason"])
        c.commit()
    except ValueError as e:
        return bad(1001, str(e))

    return ok({"record_id": fields["record_id"], "status": fields["status"],
               "duplicate": fields["duplicate"], "kind": fields["kind"],
               "work_date": fields["work_date"], "late_min": fields["late_min"],
               "shift": fields["shift"]})


# ------------------------------------------------------------------ 纠错（v3 §9.4）
@app.post("/api/v1/corrections")
async def submit_correction(body: dict = Body(...)):
    miss = need(body, "record_id")
    if miss:
        return bad(1001, "缺字段: " + ",".join(miss))
    c = conn()
    try:
        out = rules.submit_correction(c, body["record_id"], body.get("claimed_time"),
                                      body.get("reason"), body.get("submitted_by"))
        c.commit()
    except (LookupError, ValueError) as e:
        return bad(1001, str(e))
    return ok(out)


@app.get("/api/v1/corrections")
async def list_corrections(state: str = None):
    items = rules.list_corrections(conn(), state)
    for it in items:
        it["claimed_time"] = rules.hhmm(it["claimed_ts"]) if it.get("claimed_ts") else None
    return ok({"items": items, "count": len(items)})


@app.patch("/api/v1/corrections/{correction_id}")
async def decide_correction(correction_id: int, body: dict = Body(...)):
    miss = need(body, "action", "operator")
    if miss:
        return bad(1001, "缺字段: " + ",".join(miss))
    c = conn()
    try:
        out = rules.decide_correction(c, correction_id, body["action"], body["operator"],
                                      body.get("new_time"), body.get("note"))
        c.commit()
    except (LookupError, ValueError) as e:
        return bad(1001, str(e))
    return ok(out)


@app.get("/api/v1/export.csv")
async def export_csv(frm: str = Query(None, alias="from"), to: str = None, member_id: int = None):
    lo, hi = day_range(frm, to)
    sql = ("SELECT record_id,member_id,name,ts,received_at,similarity,mode,late_s,kind,status"
           " FROM records WHERE ts >= ? AND ts < ?")
    args = [lo, hi]
    if member_id:
        sql += " AND member_id = ?"
        args.append(int(member_id))
    sql += " ORDER BY ts ASC"
    rows = conn().execute(sql, args).fetchall()

    kind_cn = {"in": "上班", "out": "下班", "abnormal": "异常"}
    status_cn = {"normal": "正常", "late": "迟到", "early_leave": "早退",
                 "missing": "漏卡", "abnormal": "异常"}

    lines = ["日期,工号,姓名,打卡时间,类型,状态,相似度,补传延迟(秒)"]
    for r in rows:
        dt = datetime.fromtimestamp(r["ts"], CN)
        sim = "" if r["similarity"] is None else f"{r['similarity']:.3f}"
        lines.append(f"{dt:%Y-%m-%d},{r['member_id']},{r['name']},{dt:%H:%M:%S},"
                     f"{kind_cn.get(r['kind'], '')},{status_cn.get(r['status'], '')},"
                     f"{sim},{r['late_s']}")
    body = "\r\n".join(lines) + "\r\n"
    # Excel 打开必须带 BOM，否则中文乱码
    data = ("\ufeff" + body).encode("utf-8")
    name = f"attendance_{frm or 'all'}_{to or 'all'}.csv"
    return Response(data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------ 页面
@app.get("/me", response_class=HTMLResponse)
async def user_page():
    """用户端：查自己的打卡、录人脸、提纠错。"""
    return HTMLResponse((BASE / "user.html").read_text(encoding="utf-8"))


@app.get("/admin", response_class=HTMLResponse)
async def admin_page():
    """管理台：概览、记录、班次、补卡/纠错。纯前端调 API，不依赖模板引擎。"""
    return HTMLResponse((BASE / "admin.html").read_text(encoding="utf-8"))


@app.get("/", response_class=HTMLResponse)
async def index(frm: str = None, to: str = None, member_id: int = None):
    total, rows = query_records(frm, to, member_id, 500)
    people = len({r["member_id"] for r in rows})
    lates = sorted((r["late_s"] or 0) for r in rows)
    # 用中位数而不是均值：少数断网补传会把均值拉到几小时，失去参考意义
    med_late = lates[len(lates) // 2] if lates else 0
    late_big = sum(1 for v in lates if v > 60)

    fails = conn().execute(
        "SELECT type, similarity, reason, ts FROM events ORDER BY ts DESC LIMIT 20").fetchall()
    dev = conn().execute("SELECT * FROM devices ORDER BY last_seen DESC LIMIT 5").fetchall()

    qs = []
    if frm:
        qs.append(f"frm={frm}")
    if to:
        qs.append(f"to={to}")
    if member_id:
        qs.append(f"member_id={member_id}")
    export_url = "/api/v1/export.csv" + ("?" + "&".join(qs) if qs else "")

    trs = "".join(
        f"<tr><td>{datetime.fromtimestamp(r['ts'] , CN):%m-%d %H:%M:%S}</td>"
        f"<td>{r['member_id']}</td><td>{r['name']}</td>"
        f"<td>{r['similarity']:.3f}</td>"
        f"<td class='{'warn' if (r['late_s'] or 0) > 60 else ''}'>{r['late_s']}</td></tr>"
        for r in rows)

    fail_rows = "".join(
        f"<tr><td>{datetime.fromtimestamp(f['ts'] , CN):%m-%d %H:%M}</td>"
        f"<td>{f['type']}</td><td>{f['similarity'] if f['similarity'] is not None else '-'}</td>"
        f"<td>{f['reason'] or '-'}</td></tr>" for f in fails)

    dev_rows = "".join(
        f"<tr><td>{d['device_id']}</td><td>{d['uptime_s'] or '-'}</td>"
        f"<td>{d['rssi'] or '-'}</td><td>{d['queue_depth'] or 0}</td>"
        f"<td>{d['last_seen'] and datetime.fromtimestamp(d['last_seen'] , CN):%m-%d %H:%M}</td></tr>"
        for d in dev)

    html = f"""<!doctype html>
<html lang="zh"><head><meta charset="utf-8">
<title>人脸考勤机 v0 · 打卡记录</title>
<style>
 body{{font-family:-apple-system,"Microsoft YaHei",sans-serif;margin:0;background:#f5f6f8;color:#1a1a1a}}
 header{{background:#1b4d8f;color:#fff;padding:16px 28px}}
 header h1{{margin:0;font-size:18px;font-weight:600}}
 header p{{margin:4px 0 0;font-size:12px;opacity:.75}}
 main{{padding:20px 28px;max-width:1100px}}
 form{{display:flex;gap:10px;align-items:center;margin-bottom:16px;flex-wrap:wrap}}
 input,button{{font-size:13px;padding:6px 10px;border:1px solid #cfd6e0;border-radius:4px;background:#fff}}
 button{{background:#1b4d8f;color:#fff;border-color:#1b4d8f;cursor:pointer}}
 .cards{{display:flex;gap:12px;margin-bottom:18px;flex-wrap:wrap}}
 .card{{background:#fff;border:1px solid #e3e8ef;border-radius:6px;padding:12px 16px;min-width:120px}}
 .card b{{display:block;font-size:22px;color:#1b4d8f}}
 .card span{{font-size:12px;color:#667}}
 table{{width:100%;border-collapse:collapse;background:#fff;font-size:13px;
        border:1px solid #e3e8ef;border-radius:6px;overflow:hidden}}
 th{{background:#eef2f7;text-align:left;padding:8px 10px;font-weight:600;color:#334}}
 td{{padding:7px 10px;border-top:1px solid #eef1f5}}
 td.warn{{color:#b42318;font-weight:600}}
 h2{{font-size:14px;margin:26px 0 8px;color:#334}}
 .muted{{color:#889;font-size:12px}}
</style></head><body>
<header><h1>人脸考勤机 v0 · 打卡记录</h1>
<p>本机时间 {datetime.now():%Y-%m-%d %H:%M:%S}　·　数据来自 records 表</p></header>
<main>
<form method="get">
  <label>从 <input type="date" name="frm" value="{frm or ''}"></label>
  <label>到 <input type="date" name="to" value="{to or ''}"></label>
  <label>工号 <input type="number" name="member_id" value="{member_id or ''}" style="width:90px"></label>
  <button type="submit">查询</button>
  <a href="{export_url}"><button type="button">导出 CSV</button></a>
</form>

<div class="cards">
  <div class="card"><b>{total}</b><span>记录条数</span></div>
  <div class="card"><b>{people}</b><span>涉及人数</span></div>
  <div class="card"><b>{med_late}s</b><span>补传延迟中位数</span></div>
  <div class="card"><b>{late_big}</b><span>补传条数（&gt;60s）</span></div>
</div>

<table>
<tr><th>时间</th><th>工号</th><th>姓名</th><th>相似度</th><th>补传延迟(s)</th></tr>
{trs or '<tr><td colspan=5 class="muted">还没有记录。跑 tools/mock_device.py 灌点假数据。</td></tr>'}
</table>

<h2>失败事件（最近 20 条，用来调阈值）</h2>
<table>
<tr><th>时间</th><th>类型</th><th>相似度</th><th>原因</th></tr>
{fail_rows or '<tr><td colspan=4 class="muted">没有失败事件。</td></tr>'}
</table>

<h2>设备心跳</h2>
<table>
<tr><th>设备</th><th>运行时长(s)</th><th>RSSI</th><th>队列积压</th><th>最后心跳</th></tr>
{dev_rows or '<tr><td colspan=5 class="muted">设备还没上报过心跳。</td></tr>'}
</table>
</main></body></html>"""
    return HTMLResponse(html)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
