#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""假设备：灌打卡记录，用来测服务端和网页。

模拟三件真事：正常打卡、断网延迟补传、重复上报（event_id 相同）。

用法：
    py -3.13 tools/mock_device.py                       # 200 条
    py -3.13 tools/mock_device.py --n 50 --base http://127.0.0.1:8000
先起服务端，另开一个窗口再跑这个。
"""
import argparse
import hashlib
import json
import random
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEVICES = ROOT / "server" / "devices.json"
TZ = 8 * 3600

NAMES = ["张三", "李四", "王五", "赵六", "钱七", "孙八",
         "周九", "吴十", "郑一", "冯二", "陈三", "褚四"]


def post(base, path, payload, device_id=None, secret=None):
    data = json.dumps(payload, ensure_ascii=False).encode()
    req = urllib.request.Request(base + path, data=data, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    if device_id and secret:
        ts = payload.get("ts") or int(time.time())
        req.add_header("X-Device-Id", device_id)
        req.add_header("X-Sign", hashlib.md5(f"{device_id}{secret}{ts}".encode()).hexdigest())
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--device", default="cam-01")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    random.seed(args.seed)
    secret = None
    if DEVICES.exists():
        secret = json.loads(DEVICES.read_text(encoding="utf-8")).get(args.device)
        print(f"检测到 devices.json，用密钥签名（{args.device}）")

    # 1) 先建人
    for i, name in enumerate(NAMES, 1):
        post(args.base, "/api/v1/members",
             {"member_id": i, "name": name, "enrolled_at": int(time.time()) - 86400,
              "feature_version": "sface-int8-v1"})
    print(f"成员 {len(NAMES)} 人已同步")

    # 2) 造打卡：八成是刚刚打卡（延迟几秒），两成是断网后补传（延迟可到几十小时）
    now_ts = time.time()
    dup = late = failed = 0
    seen = []
    for k in range(args.n):
        if random.random() < 0.85:
            back = random.uniform(0, 45)              # 当场上报，延迟几十秒内
        else:
            back = random.uniform(3600, 86400 * 3)    # 断网补传，几小时到三天
            late += 1
        ts = int(now_ts - back)

        mid = random.randint(1, len(NAMES))
        payload = {
            "device_id": args.device,
            "event_id": str(uuid.uuid4()),
            "member_id": mid,
            "name": NAMES[mid - 1],
            "ts": ts,
            "similarity": round(random.uniform(0.45, 0.92), 3),
            "mode": "checkin",
        }

        try:
            r = post(args.base, "/api/v1/attendance", payload, args.device, secret)
        except urllib.error.URLError as e:
            print(f"连不上服务端：{e}. 先启动 server/app.py")
            return 1
        if r.get("code") != 0:
            failed += 1
            continue
        seen.append(payload)

        # 5% 概率重发一次（模拟 ACK 丢失后重传）
        if random.random() < 0.05 and seen:
            post(args.base, "/api/v1/attendance", payload, args.device, secret)
            dup += 1

    # 3) 造失败事件
    for k in range(max(5, args.n // 25)):
        ts = int(now_ts - random.uniform(0, 86400 * 2))
        kind = random.choice(["no_face", "low_similarity", "bad_quality"])
        payload = {"device_id": args.device, "event_id": str(uuid.uuid4()), "ts": ts, "type": kind}
        if kind == "low_similarity":
            payload["similarity"] = round(random.uniform(0.10, 0.40), 3)
            payload["reason"] = random.choice(["too_far", "side_face"])
        else:
            payload["reason"] = random.choice(["too_far", "blur", "dark"])
        post(args.base, "/api/v1/event", payload, args.device, secret)

    # 4) 一条心跳
    post(args.base, "/api/v1/heartbeat",
         {"device_id": args.device, "ts": int(time.time()), "uptime_s": 3600 * 5,
          "free_heap": 145 * 1024, "rssi": -58, "queue_depth": 3,
          "success_rate_1h": 0.94, "fw_version": "v0.1.0"})

    print(f"\n打卡 {len(seen)} 条（含重复重发 {dup} 条）　失败事件 {max(5, args.n // 25)} 条")
    print(f"打开 {args.base} 看效果；导出 {args.base}/api/v1/export.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
