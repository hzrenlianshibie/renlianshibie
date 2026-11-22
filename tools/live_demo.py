#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""实时人脸打卡 demo（笔记本摄像头版）。

两个模式：
    py -3.13 tools/live_demo.py --enroll 张三     # 现场录入一个人（拍 5 帧）
    py -3.13 tools/live_demo.py                   # 实时识别，屏上出姓名

可选：识别后调云端接口，而不是本地比对（11/17 联调时用）
    py -3.13 tools/live_demo.py --api http://1.2.3.4:8000/api/v1/recognize

按键：
    q 退出      s 截图保存到 outputs/

为什么要有这个：评审看的是"能不能用"，不是文档写得好不好。
现场录一个人 → 让他走开再回来 → 认出来了，这段比十页 PPT 有说服力。
"""
import argparse
import csv
import json
import os
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
DET_MODEL = ROOT / "models" / "face_detection_yunet_2023mar.onnx"
REC_MODEL = ROOT / "models" / "face_recognition_sface_2021dec.onnx"
# 必须和服务端用同一个库（server/recognizer.py），否则演示里录的人，
# 服务端一个都认不到——2026-11-22 踩过一次：这边写 outputs/，那边读 tools/。
DB_PATH = Path(os.environ.get("FACE_DB") or (ROOT / "tools" / "faces_db.json"))
LOG_PATH = ROOT / "outputs" / "demo_records.csv"

THRESHOLD = 0.55        # 本机摄像头下同人实测 0.70—0.90，取 0.55 留安全余量
                        # （0.39 是 LFW 糊图标定值，那批图同人最低才 0.43，不能直接搬过来）
DEBOUNCE_SEC = 10       # 同一个人 10 秒内只记一次
TITLE = "人脸考勤机 v0 · 实时演示"

sys.stdout.reconfigure(encoding="utf-8")


# ---------------------------------------------------------------- 工具
def ascii_path(p):
    """OpenCV 的 ONNX 读取器打不开中文路径，先拷到临时 ASCII 目录。"""
    import shutil
    import tempfile

    p = Path(p)
    if str(p).isascii():
        return str(p)
    cache = Path(tempfile.gettempdir()) / "dsh_face_models"
    cache.mkdir(parents=True, exist_ok=True)
    dst = cache / p.name
    if not dst.exists() or dst.stat().st_size != p.stat().st_size:
        shutil.copyfile(p, dst)
    return str(dst)


_FONT = None


def font(size):
    global _FONT
    if _FONT is None:
        for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf"):
            f = Path("C:/Windows/Fonts") / name
            if f.exists():
                _FONT = str(f)
                break
    try:
        return ImageFont.truetype(_FONT, size)
    except Exception:
        return ImageFont.load_default()


def draw_text_cn(frame, text, xy, size=22, color=(0, 255, 0)):
    """OpenCV 画不了中文，转成 PIL 画完再转回来。"""
    pil = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    d = ImageDraw.Draw(pil)
    d.text(xy, text, font=font(size), fill=(color[2], color[1], color[0]))  # BGR -> RGB
    return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)


def overlay_bar(frame, height=44, alpha=0.45):
    """画面顶部压一条半透明黑带，保证白字在任何背景下都看得清。"""
    bar = frame.copy()
    cv2.rectangle(bar, (0, 0), (frame.shape[1], height), (0, 0, 0), -1)
    cv2.addWeighted(bar, alpha, frame, 1 - alpha, 0, frame)
    return frame


def cosine(a, b):
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


# ---------------------------------------------------------------- 人脸库
def load_db():
    if DB_PATH.exists():
        return json.loads(DB_PATH.read_text(encoding="utf-8"))
    return {}


def save_db(db):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    DB_PATH.write_text(json.dumps(db, ensure_ascii=False), encoding="utf-8")


def log_record(name, score):
    new = not LOG_PATH.exists()
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["日期", "时间", "姓名", "相似度"])
        now = datetime.now()
        w.writerow([f"{now:%Y-%m-%d}", f"{now:%H:%M:%S}", name, f"{score:.3f}"])


# ---------------------------------------------------------------- 摄像头
def open_cam(index=0):
    for backend in (cv2.CAP_DSHOW, cv2.CAP_ANY):
        cap = cv2.VideoCapture(index, backend)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            return cap
        cap.release()
    return None


def make_models():
    det = cv2.FaceDetectorYN.create(ascii_path(DET_MODEL), "", (1280, 720), 0.7, 0.3, 500)
    rec = cv2.FaceRecognizerSF.create(ascii_path(REC_MODEL), "")
    return det, rec


def biggest_face(img, det):
    h, w = img.shape[:2]
    det.setInputSize((w, h))
    _, faces = det.detect(img)
    if faces is None or len(faces) == 0:
        return None
    return sorted(faces, key=lambda f: f[2] * f[3], reverse=True)[0]


# ---------------------------------------------------------------- 录入
def face_quality(frame, face):
    """返回 (脸宽, 模糊度, 亮度)。模糊度用拉普拉斯方差，越大越清晰。"""
    x, y, w, h = face[:4].astype(int)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    roi = gray[max(y, 0):y + h, max(x, 0):x + w]
    if roi.size == 0:
        return 0, 0.0, 0.0
    return int(w), float(cv2.Laplacian(roi, cv2.CV_64F).var()), float(roi.mean())


# 采集门槛。低于这些值的那一帧不计数，屏上会告诉你缺什么。
Q_FACE_W = 110      # 脸宽至少 110 像素
Q_BLUR = 60.0       # 拉普拉斯方差
Q_BRIGHT = (50, 215)

PROMPTS = ["正对镜头", "稍微左转", "稍微右转", "抬高一点", "保持住"]

# 采集判定门槛
Q_FACE_W = 110
Q_BLUR = 60.0
Q_BRIGHT = (50, 215)
OUTLIER_AVG = 0.45      # 某帧与其余帧的平均相似度低于此值，判为离群帧剔除
MIN_PAIR_SIM = 0.40     # 剔除后任意两帧的最低相似度，低于此值整轮重来
MAX_ROUNDS = 3          # 最多自动重来几轮


def capture_pass(det, rec, count=5):
    """跑一次采集。返回 (feats, quals)；用户按 q 中止时返回 (None, None)。"""
    cap = open_cam()
    if cap is None:
        print("打不开摄像头。检查：有没有摄像头、有没有被别的程序占用（微信/腾讯会议）。")
        return None, None

    # 三秒准备
    t0 = time.time()
    while True:
        left = 3 - int(time.time() - t0)
        if left <= 0:
            break
        ok, frame = cap.read()
        if not ok:
            cap.release()
            return None, None
        frame = draw_text_cn(frame, f"准备… {left}", (40, 40), 56, (0, 200, 255))
        frame = draw_text_cn(frame, "站到镜头前 50 厘米左右", (40, 120), 26, (200, 200, 200))
        cv2.imshow(TITLE, frame)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            cap.release()
            cv2.destroyAllWindows()
            return None, None

    feats, quals = [], []
    last = 0.0
    aborted = False

    while len(feats) < count:
        ok, frame = cap.read()
        if not ok:
            break
        face = biggest_face(frame, det)

        if face is None:
            frame = draw_text_cn(frame, "没看到人脸，请靠近一点", (20, 20), 28, (0, 165, 255))
        else:
            w, blur, bright = face_quality(frame, face)
            reason = None
            if w < Q_FACE_W:
                reason = f"脸太小（{w}px），再靠近一点"
            elif blur < Q_BLUR:
                reason = f"画面糊（{blur:.0f}），别动"
            elif not (Q_BRIGHT[0] <= bright <= Q_BRIGHT[1]):
                reason = f"光线不对（{bright:.0f}），调一下"

            if reason:
                frame = draw_text_cn(frame, reason, (20, 20), 26, (0, 165, 255))
            elif time.time() - last >= 0.9:
                aligned = rec.alignCrop(frame, face)
                feats.append(rec.feature(aligned).flatten())
                quals.append((w, blur, bright))
                last = time.time()
                print(f"  第 {len(feats)} 帧：脸宽 {w}px  清晰度 {blur:.0f}  亮度 {bright:.0f}")
            else:
                frame = draw_text_cn(frame, "保持住…", (20, 20), 28, (0, 200, 0))

            hint = PROMPTS[min(len(feats), count - 1)]
            frame = draw_text_cn(frame, f"请 {hint}", (20, 60), 30, (0, 220, 120))
            frame = draw_text_cn(frame, f"{len(feats)}/{count}", (20, 110), 30, (0, 220, 120))

        cv2.imshow(TITLE, frame)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            aborted = True
            break

    cap.release()
    cv2.destroyAllWindows()
    return (None, None) if aborted else (feats, quals)


def drop_outliers(feats):
    """剔除与整体差异过大的帧。返回 (保留的帧, 被剔除的序号(从 1 开始))。"""
    n = len(feats)
    if n < 3:
        return feats, []
    avg = []
    for i in range(n):
        others = [cosine(feats[i], feats[j]) for j in range(n) if j != i]
        avg.append(sum(others) / len(others))
    keep = [feats[i] for i in range(n) if avg[i] >= OUTLIER_AVG]
    dropped = [i + 1 for i in range(n) if avg[i] < OUTLIER_AVG]
    return keep, dropped


def do_enroll(name, count=5):
    det, rec = make_models()
    print(f"\n录入「{name}」：倒计时结束后按提示转一下头。不合格会自动重来，按 q 中止。")

    for rnd in range(1, MAX_ROUNDS + 1):
        if rnd > 1:
            print(f"\n—— 第 {rnd} 轮 ——")

        feats, _ = capture_pass(det, rec, count)
        if feats is None:
            print("已中止。")
            return 1

        if len(feats) < 3:
            print(f"本轮只采到 {len(feats)} 帧，不够。稍等，自动重来。")
            time.sleep(1.5)
            continue

        kept, dropped = drop_outliers(feats)
        if dropped:
            print(f"剔除离群帧：第 {'、'.join(map(str, dropped))} 帧（与其它帧差别太大）")
        if len(kept) < 3:
            print("剔除后不足 3 帧，自动重来。")
            time.sleep(1.5)
            continue

        sims = [cosine(kept[i], kept[j]) for i in range(len(kept)) for j in range(i + 1, len(kept))]
        s_min, s_mean = min(sims), sum(sims) / len(sims)
        print(f"本轮判定：{len(kept)} 帧  最低 {s_min:.3f}  平均 {s_mean:.3f}")

        if s_min >= MIN_PAIR_SIM:
            db = load_db()
            db[name] = [f.tolist() for f in kept]
            save_db(db)
            print(f"\n合格，已保存「{name}」{len(kept)} 帧。库里现在 {len(db)} 人：{', '.join(db)}")
            return 0

        print(f"最低分 {s_min:.3f} < {MIN_PAIR_SIM}，这轮不要，自动重来。")
        time.sleep(1.0)

    print(f"\n{MAX_ROUNDS} 轮都没过。多半是环境问题，按顺序排查：")
    print("  1. 开灯，别背光（背后有窗户会糊成剪影）")
    print("  2. 站到 50 厘米内，脸占画面三分之一以上")
    print("  3. 转头别超过 30°，慢一点")
    return 1


# ---------------------------------------------------------------- 识别
def call_api(url, jpeg_bytes, device_id="cam-01", timeout=5):
    """调云端 /recognize，返回 (name, similarity)。失败返回 (None, 0)。"""
    boundary = "----demo"
    head = (f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="device_id"\r\n\r\n{device_id}\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="image"; filename="f.jpg"\r\n'
            f"Content-Type: image/jpeg\r\n\r\n").encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    body = head + jpeg_bytes + tail
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode()).get("data") or {}
            return data.get("name"), float(data.get("similarity") or 0)
    except Exception as e:
        print(f"调云端失败：{type(e).__name__}: {e}")
        return None, 0.0


def do_live(api_url=None):
    cap = open_cam()
    if cap is None:
        print("打不开摄像头。检查：有没有摄像头、有没有被别的程序占用。")
        return 1

    det, rec = make_models()
    db = load_db()
    if not db and not api_url:
        print("库里一个人都没有。先录一个：")
        print("  py -3.13 tools/live_demo.py --enroll 张三")
        return 1

    print(f"库里有 {len(db)} 人：{', '.join(db) if db else '（本地库为空）'}")
    print("识别模式：" + (f"云端 {api_url}" if api_url else "本地比对"))
    print("按 q 退出，s 截图。")

    last_seen = {}
    fps = 0.0
    t_prev = time.time()
    shots = 0

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t_now = time.time()
        fps = 0.85 * fps + 0.15 / max(t_now - t_prev, 1e-6)
        t_prev = t_now

        face = biggest_face(frame, det)
        if face is not None:
            x, y, w, h = face[:4].astype(int)
            aligned = rec.alignCrop(frame, face)
            feat = rec.feature(aligned).flatten()

            if api_url:
                # 联调模式：把这一帧发上去，由云端判断
                ok_jpg, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                name, score = call_api(api_url, buf.tobytes()) if ok_jpg else (None, 0.0)
            else:
                name, score = None, 0.0
                for person, feats in db.items():
                    s = max(cosine(feat, np.array(f)) for f in feats)
                    if s > score:
                        name, score = person, s
                if score < THRESHOLD:
                    name = None

            if name:
                color = (0, 200, 0)
                label = f"{name}  {score:.2f}"
                now = time.time()
                if now - last_seen.get(name, 0) > DEBOUNCE_SEC:
                    last_seen[name] = now
                    log_record(name, score)
                    print(f"[打卡] {datetime.now():%H:%M:%S}  {name}  {score:.3f}")
            else:
                color = (0, 140, 255)
                label = "未注册" if score < 0.2 else f"看不清  {score:.2f}"

            cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)
            frame = draw_text_cn(frame, label, (x, max(y - 34, 0)), 26, color)

        frame = overlay_bar(frame)
        stamp = datetime.now().strftime("%H:%M:%S")
        frame = draw_text_cn(frame, f"{stamp}   {fps:.0f} FPS   今日打卡 {len(last_seen)} 人", (16, 10), 24, (255, 255, 255))
        cv2.imshow(TITLE, frame)

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        if key == ord("s"):
            shots += 1
            out = ROOT / "outputs" / f"demo_shot_{shots}.jpg"
            out.parent.mkdir(parents=True, exist_ok=True)
            ok_jpg, buf = cv2.imencode(".jpg", frame)
            if ok_jpg:
                out.write_bytes(buf.tobytes())
            print(f"截图 -> {out.relative_to(ROOT)}")

    cap.release()
    cv2.destroyAllWindows()
    if last_seen:
        print(f"\n本次共 {len(last_seen)} 人打卡，记录在 {LOG_PATH.relative_to(ROOT)}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--enroll", metavar="姓名", help="录入一个人")
    ap.add_argument("--api", metavar="URL", help="改调云端接口")
    ap.add_argument("--list", action="store_true", help="看库里有哪些人")
    args = ap.parse_args()

    if args.list:
        db = load_db()
        print(f"{len(db)} 人：" + (", ".join(db) if db else "（空）"))
        return 0
    if args.enroll:
        return do_enroll(args.enroll)
    return do_live(args.api)


if __name__ == "__main__":
    sys.exit(main())
