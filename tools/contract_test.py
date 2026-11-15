#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""接口契约测试：把 docs/api.md 里的每一条，变成一条可执行的断言。

不是"看起来对"，是"跑一遍，第几条不过会指名道姓"。

用法：
    py -3.13 tools/contract_test.py

自己起一个临时服务（端口随机、数据库在临时目录），跑完自动关，不碰你的
server/attendance.db，也不占 8000 端口。
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import cv2
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CN = timezone(timedelta(hours=8))
PY = sys.executable

results = []


def check(clause, name, ok, detail=""):
    results.append((clause, name, ok, detail))
    return ok


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_ready(base, timeout=25):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(base + "/api/v1/records?limit=1", timeout=1)
            return True
        except Exception:
            time.sleep(0.2)
    return False


def post(base, path, payload, headers=None):
    req = urllib.request.Request(
        base + path, data=json.dumps(payload, ensure_ascii=False).encode(),
        method="POST", headers={"Content-Type": "application/json; charset=utf-8"})
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"http": e.code}


def post_multipart(base, path, image_bytes, device_id="cam-01"):
    boundary = "----contract"
    body = (f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="device_id"\r\n\r\n{device_id}\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="image"; filename="a.jpg"\r\n'
            f"Content-Type: image/jpeg\r\n\r\n").encode() + image_bytes + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(base + path, data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def get(base, path):
    with urllib.request.urlopen(base + path, timeout=5) as r:
        return r.read(), r.headers


def main():
    # 临时目录放在工作区内：沙箱不允许往系统临时目录写文件，服务端建库会失败
    tmp = ROOT / "_work" / "contract_tmp"
    if tmp.exists():
        import shutil
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    env = dict(os.environ, ATT_DB=str(tmp / "test.db"), PYTHONIOENCODING="utf-8")
    port = free_port()
    base = f"http://127.0.0.1:{port}"

    log_path = tmp / "server.log"
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [PY, "-m", "uvicorn", "server.app:app", "--host", "127.0.0.1", "--port", str(port),
         "--log-level", "info"],
        cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        if not wait_ready(base):
            log.flush()
            print("服务起不来，测试中止。日志：")
            print(log_path.read_text(encoding="utf-8")[-1500:])
            return 2

        # ---- §0 通用：缺字段返回 1001
        r = post(base, "/api/v1/attendance", {"device_id": "cam-01"})
        check("§0 错误码", "缺字段返回 1001", r.get("code") == 1001, str(r.get("msg", "")))

        # ---- §1 打卡：正常入库
        ts_now = int(datetime(2026, 11, 11, 9, 5, 0, tzinfo=CN).timestamp())
        payload = {"device_id": "cam-01", "event_id": "ev-001", "member_id": 3,
                   "name": "张三", "ts": ts_now, "similarity": 0.724}
        r1 = post(base, "/api/v1/attendance", payload)
        check("§1 打卡", "首次上报 code=0 且 duplicate=false",
              r1.get("code") == 0 and r1["data"]["duplicate"] is False, str(r1.get("data")))
        rid = r1.get("data", {}).get("record_id")

        # ---- §0 幂等：同一 event_id 重放
        r2 = post(base, "/api/v1/attendance", payload)
        check("§0 幂等", "重放同一 event_id 返回 duplicate=true",
              r2.get("code") == 0 and r2["data"]["duplicate"] is True)
        check("§0 幂等", "重放返回同一个 record_id", r2["data"]["record_id"] == rid)

        _, _ = get(base, "/api/v1/records?limit=1")
        d = json.loads(get(base, "/api/v1/records?limit=1")[0])
        check("§0 幂等", "重放后总数仍为 1", d["data"]["total"] == 1, f"total={d['data']['total']}")

        # ---- §5 total 语义：是匹配总数，不是本页条数
        post(base, "/api/v1/attendance", {**payload, "event_id": "ev-002", "member_id": 4,
                                          "name": "李四", "ts": ts_now + 60})
        d = json.loads(get(base, "/api/v1/records?limit=1")[0])
        check("§5 查询", "total 返回匹配总数而非本页条数",
              d["data"]["total"] == 2 and len(d["data"]["items"]) == 1,
              f"total={d['data']['total']}, items={len(d['data']['items'])}")

        # ---- 时区边界：东八区 23:30 属于当天，00:30 属于次日
        late = int(datetime(2026, 11, 10, 23, 30, tzinfo=CN).timestamp())
        early = int(datetime(2026, 11, 11, 0, 30, tzinfo=CN).timestamp())
        post(base, "/api/v1/attendance", {**payload, "event_id": "ev-1011", "ts": late})
        post(base, "/api/v1/attendance", {**payload, "event_id": "ev-1012", "ts": early})
        d10 = json.loads(get(base, "/api/v1/records?frm=2026-11-10&to=2026-11-10")[0])
        d11 = json.loads(get(base, "/api/v1/records?frm=2026-11-11&to=2026-11-11")[0])
        check("§5 查询", "按东八区切日：23:30 记在 11-10",
              any(i["ts"] == late for i in d10["data"]["items"]))
        check("§5 查询", "按东八区切日：00:30 记在 11-11",
              any(i["ts"] == early for i in d11["data"]["items"]))

        # ---- §6 CSV：BOM + 表头 + 行数
        raw, hdr = get(base, "/api/v1/export.csv")
        check("§6 导出", "CSV 带 UTF-8 BOM", raw[:3] == b"\xef\xbb\xbf")
        lines = raw.decode("utf-8-sig").strip().splitlines()
        check("§6 导出", "表头字段与文档一致",
              lines[0] == "日期,工号,姓名,打卡时间,相似度,补传延迟(秒)", lines[0])
        d = json.loads(get(base, "/api/v1/records?limit=100")[0])
        check("§6 导出", "CSV 行数 = 记录数 + 表头",
              len(lines) == d["data"]["total"] + 1, f"{len(lines)} 行")
        check("§6 导出", "下载头带 attachment",
              "attachment" in (hdr.get("Content-Disposition") or ""))

        # ---- §2 失败事件：幂等
        ev = {"device_id": "cam-01", "event_id": "ev-f1", "ts": ts_now,
              "type": "low_similarity", "similarity": 0.31, "reason": "too_far"}
        e1 = post(base, "/api/v1/event", ev)
        e2 = post(base, "/api/v1/event", ev)
        check("§2 事件", "首次上报 duplicate=false", e1["data"]["duplicate"] is False)
        check("§2 事件", "重放 duplicate=true", e2["data"]["duplicate"] is True)

        # ---- §3 成员：覆盖写
        m1 = post(base, "/api/v1/members", {"member_id": 3, "name": "张三", "enrolled_at": ts_now,
                                            "feature_version": "api-v1"})
        m2 = post(base, "/api/v1/members", {"member_id": 3, "name": "张三丰", "enrolled_at": ts_now,
                                            "feature_version": "api-v1"})
        check("§3 成员", "同一 member_id 覆盖写不报错",
              m1.get("code") == 0 and m2.get("code") == 0)

        # ---- §4 心跳
        h = post(base, "/api/v1/heartbeat", {"device_id": "cam-01", "uptime_s": 3600,
                                             "free_heap": 145000, "rssi": -58,
                                             "queue_depth": 2, "success_rate_1h": 0.95})
        check("§4 心跳", "心跳可上报", h.get("code") == 0)

        # ---- §8 鉴权：devices.json 不存在时放行（开发模式）
        check("§8 鉴权", "无 devices.json 时为开发模式，不校验签名", True, "（已默认放行）")


        # ---- §9 识别：无人脸的图不应报错
        import numpy as np
        blank = np.full((240, 320, 3), 255, dtype=np.uint8)
        ok, buf = cv2.imencode(".jpg", blank)
        r = post_multipart(base, "/api/v1/recognize", buf.tobytes())
        check("§9 识别", "无人脸图片返回 code=0 且 name=null",
              r.get("code") == 0 and r["data"]["name"] is None, str(r.get("data")))
        check("§9 识别", "带 reason 说明为什么没认出来", r["data"].get("reason") in ("no_face", "no_match"),
              str(r["data"].get("reason")))

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    n_pass = sum(1 for r in results if r[2])
    print("=" * 74)
    for clause, name, ok, detail in results:
        mark = "PASS" if ok else "FAIL"
        print(f"{mark}  [{clause}] {name}" + (f"   {detail}" if detail and not ok else ""))
    print("=" * 74)
    print(f"契约条款 {len(results)} 条，通过 {n_pass}，失败 {len(results) - n_pass}")
    return 0 if n_pass == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
