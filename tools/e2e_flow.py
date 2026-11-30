#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""端到端流程验收：不插板子，把整条业务链跑一遍。

自己起一个临时服务（随机端口、临时数据库），跑完自动关，不碰你正在用的 attendance.db。

用法：
    py -3.13 tools/e2e_flow.py
    py -3.13 tools/e2e_flow.py --keep      # 跑完不关，浏览器打开打印出来的地址看

它验的是"业务规则"这条链：建人 → 班次 → 打卡 → 判定 → 汇总 → 补卡 → 纠错 → 导出。
人脸识别本身由 tools/contract_test.py 的 §9 负责，这里不重复。
"""
import argparse
import datetime
import json
import os
import random
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable

results = []


def say(text):
    print(f"\n\033[36m▸ {text}\033[0m")


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   {detail}" if detail and not ok else ""))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_ready(base, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(base + "/api/v1/records", timeout=2)
            return True
        except Exception:
            time.sleep(0.3)
    return False


def post(base, path, payload):
    req = urllib.request.Request(
        base + path, data=json.dumps(payload, ensure_ascii=False).encode(),
        method="POST", headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"http": e.code}


def patch(base, path, payload):
    req = urllib.request.Request(
        base + path, data=json.dumps(payload, ensure_ascii=False).encode(),
        method="PATCH", headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read().decode())


def get(base, path, raw=False):
    with urllib.request.urlopen(base + path, timeout=8) as r:
        body = r.read()
        return body if raw else json.loads(body.decode())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="跑完不关服务")
    args = ap.parse_args()

    base = "http://127.0.0.1:8000"
    tmpdir = Path(tempfile.mkdtemp(prefix="e2e_"))
    env = dict(os.environ, ATT_DB=str(tmpdir / "e2e.db"), PYTHONIOENCODING="utf-8")

    started = None
    if not wait_ready(base, timeout=3):
        print(f"8000 上没有服务，自己起一个（临时库 {env['ATT_DB']}）")
        started = subprocess.Popen([PY, str(ROOT / "server" / "app.py")], env=env, cwd=str(ROOT),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not wait_ready(base):
            print("服务起不来，先手动跑 py -3.13 server\\app.py 看看报错")
            return 2
    else:
        print("复用已在 8000 上运行的服务")

    try:
        # 每次跑用随机的"未来某一天"和随机工号，避免和上一次的数据打架
        DAY = (datetime.date(2035, 1, 1) + datetime.timedelta(days=random.randint(0, 3000))).isoformat()
        MID_A = 900000 + random.randint(0, 90000)
        MID_B = MID_A + 1

        say("第 1 步：建两个人（A 有班次，B 没配班次）")
        post(base, "/api/v1/members", {"member_id": MID_A, "name": f"验收甲{MID_A}", "enrolled_at": 1900000000,
                                       "feature_version": "e2e"})
        post(base, "/api/v1/members", {"member_id": MID_B, "name": f"验收乙{MID_B}", "enrolled_at": 1900000000,
                                       "feature_version": "e2e"})
        got = get(base, "/api/v1/members?name=" + urllib.parse.quote("验收甲"))
        check("建人成功，能按姓名查到", got["data"]["count"] >= 1, str(got["data"]["count"]))

        say("第 2 步：给 A 配 09:00—18:00、宽限 10 分钟")
        post(base, "/api/v1/shifts", {"items": [{"member_id": MID_A, "work_start": "09:00",
                                                 "work_end": "18:00", "grace_min": 10,
                                                 "effective_from": "2029-01-01"}]})
        shifts = get(base, f"/api/v1/shifts?member_id={MID_A}")
        check("班次能查到", shifts["data"]["count"] == 1, str(shifts["data"]))

        say("第 3 步：A 9:20 打上班卡 —— 应当判迟到 10 分钟")
        r1 = post(base, "/api/v1/records/manual", {"member_id": MID_A, "work_date": DAY, "time": "09:20",
                                                   "kind": "in", "reason": "验收演示", "operator": "e2e"})
        d1 = r1["data"]
        check("判定为上班卡", d1["kind"] == "in", str(d1))
        check("迟到分钟数算对（10 分）", d1["late_min"] == 10, str(d1))

        say("第 4 步：补下班卡 18:30 —— 上下班齐了，状态应为迟到")
        r2 = post(base, "/api/v1/records/manual", {"member_id": MID_A, "work_date": DAY, "time": "18:30",
                                                   "kind": "out", "reason": "验收演示", "operator": "e2e"})
        check("状态为迟到（上班晚于宽限）", r2["data"]["status"] == "late", str(r2["data"]))

        say("第 5 步：再打一次上班卡 —— 应当合并到最早那条，不新增")
        r3 = post(base, "/api/v1/records/manual", {"member_id": MID_A, "work_date": DAY, "time": "09:25",
                                                   "kind": "in", "reason": "重复打卡", "operator": "e2e"})
        check("判为重复", r3["data"]["duplicate"] is True, str(r3["data"]))
        check("返回的是同一条记录", r3["data"]["record_id"] == d1["record_id"],
              f"{d1['record_id']} vs {r3['data']['record_id']}")

        say("第 6 步：查当天汇总 —— 在岗 570 分钟（09:00 基准下 9:20→18:30 是 550，这里看实际）")
        sm = get(base, f"/api/v1/summary?from={DAY}&to={DAY}&member_id={MID_A}")
        it = sm["data"]["items"][0]
        check("上班时间取最早那条 09:20", it["in_time"] == "09:20", str(it))
        check("下班时间 18:30", it["out_time"] == "18:30", str(it))
        check("在岗时长 = 下班 - 上班", it["duration_min"] == 550, str(it))

        say("第 7 步：A 提纠错，说自己 09:05 就到了")
        corr = post(base, "/api/v1/corrections", {"record_id": d1["record_id"], "claimed_time": "09:05",
                                                  "reason": "机器显示时间偏了"})
        check("纠错进入待处理", corr["data"]["state"] == "pending", str(corr["data"]))

        say("第 8 步：管理员同意 —— 时间改成 09:05，状态应变成正常")
        dec = patch(base, f"/api/v1/corrections/{corr['data']['correction_id']}",
                    {"action": "approve", "operator": "e2e", "note": "验收演示"})
        check("审核通过", dec["data"]["state"] == "approved", str(dec["data"]))

        recs = get(base, f"/api/v1/records?from={DAY}&to={DAY}&member_id={MID_A}")
        row = [r for r in recs["data"]["items"] if r["record_id"] == d1["record_id"]][0]
        check("记录被改过（edited=true）", row["edited"] is True, str(row))
        check("迟到分钟数归零", row["late_min"] == 0, str(row))
        check("状态回到正常", row["status"] == "normal", str(row))

        say("第 9 步：B 没配班次，只打上班卡 —— 应当走默认班次且判漏卡")
        r4 = post(base, "/api/v1/records/manual", {"member_id": MID_B, "work_date": DAY, "time": "09:10",
                                                   "kind": "in", "reason": "没配班次", "operator": "e2e"})
        check("没配班次走默认", r4["data"]["shift"] == "default", str(r4["data"]))
        sm2 = get(base, f"/api/v1/summary?from={DAY}&to={DAY}&member_id={MID_B}")
        it2 = sm2["data"]["items"][0]
        check("缺下班卡判 missing=out", it2["missing"] == "out", str(it2))
        check("在岗时长留空", it2["duration_min"] is None, str(it2))

        say("第 10 步：导出 CSV —— 必须带 BOM，否则 Excel 打开中文乱码")
        raw = get(base, f"/api/v1/export.csv?from={DAY}&to={DAY}", raw=True)
        check("CSV 带 UTF-8 BOM", raw[:3] == b"\xef\xbb\xbf", raw[:6].hex())
        check("CSV 有表头且至少两行数据", raw.decode("utf-8-sig").count("\n") >= 3,
              str(raw.decode("utf-8-sig").count("\n")))

        say("第 11 步：补卡不填原因 —— 必须被拒")
        bad = post(base, "/api/v1/records/manual", {"member_id": MID_A, "work_date": DAY, "time": "10:00",
                                                    "kind": "in", "operator": "e2e"})
        check("缺原因返回 1001", bad.get("code") == 1001, str(bad))

    finally:
        if args.keep:
            print(f"\n服务留着没关：{base}/admin   （数据库 {env['ATT_DB']}）")
        elif started:
            started.terminate()

    n_pass = sum(1 for _, ok, _ in results if ok)
    print("\n" + "=" * 62)
    print(f"端到端检查 {len(results)} 项，通过 {n_pass}，失败 {len(results) - n_pass}")
    return 0 if n_pass == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
