#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""PC 端参考链路：检测 → 对齐 112×112 → 128 维特征 → 两两余弦（SFace 是 128 维，不是 512）。

这里跑的是 OpenCV 的 YuNet + SFace，**不是**板子上的 MTMN + FaceNet。
它能告诉你的只有三件事：流程该怎么搭、质量门限该定多少、阈值大概在什么区间。
两套模型的特征向量不能混用，别把这里的数值直接抄进固件。

数据放法（一个人一个文件夹）：
    data/test/
        张三/ 01.jpg 02.jpg ...
        李四/ 01.jpg ...

用法：
    py -3.13 tools/pc_pipeline.py --smoke data/test/_smoke/largest_selfie.jpg
    py -3.13 tools/pc_pipeline.py --data data/test --out outputs
"""
import argparse
import shutil
import sys
import tempfile
from itertools import combinations
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DET_MODEL = ROOT / "models" / "face_detection_yunet_2023mar.onnx"
REC_MODEL = ROOT / "models" / "face_recognition_sface_2021dec.onnx"
IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp"}

sys.stdout.reconfigure(encoding="utf-8")


def ascii_path(p):
    """OpenCV 的 ONNX 读取器在 Windows 上打不开含中文的路径。

    本项目目录就叫“人脸考勤机”，所以加载模型前先把它拷到纯 ASCII 的临时目录。
    拷贝一次后按大小复用，不会每次运行都重拷 38 MB。
    """
    p = Path(p)
    if str(p).isascii():
        return str(p)
    cache = Path(tempfile.gettempdir()) / "dsh_face_models"
    cache.mkdir(parents=True, exist_ok=True)
    dst = cache / p.name
    if not dst.exists() or dst.stat().st_size != p.stat().st_size:
        shutil.copyfile(p, dst)
    return str(dst)


def read_image(path):
    """读图。必须走 fromfile+imdecode：cv2.imread 在中文路径下返回 None。

    顺带解决“后缀是 .jpg、内容其实是 PNG”的脏数据——imdecode 按内容嗅探格式。
    """
    buf = np.fromfile(str(path), dtype=np.uint8)
    if buf.size == 0:
        return None
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def make_detector(width, height):
    return cv2.FaceDetectorYN.create(
        ascii_path(DET_MODEL), "", (width, height),
        score_threshold=0.6, nms_threshold=0.3, top_k=500,
    )


def embed(img, detector, recognizer):
    """返回 (112×112 对齐人脸, 特征向量, 检出人数)。SFace 是 128 维。"""
    h, w = img.shape[:2]
    detector.setInputSize((w, h))
    _, faces = detector.detect(img)
    if faces is None or len(faces) == 0:
        return None, None, 0
    # 取最大的一张脸：站得最近的那个人
    faces = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)
    aligned = recognizer.alignCrop(img, faces[0])
    feature = recognizer.feature(aligned).flatten()
    return aligned, feature, len(faces)


def cosine(a, b):
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


def quality(img, face):
    """v0 的三条门限，和固件里保持同一套口径。"""
    x, y, w, h = face[:4]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    roi = gray[int(y):int(y + h), int(x):int(x + w)]
    if roi.size == 0:
        return {"face_w": int(w), "blur": 0.0, "bright": 0.0}
    return {
        "face_w": int(w),
        "blur": float(cv2.Laplacian(roi, cv2.CV_64F).var()),
        "bright": float(roi.mean()),
    }


def check_models():
    missing = [p.name for p in (DET_MODEL, REC_MODEL) if not p.exists()]
    if missing:
        print("缺模型：" + "、".join(missing))
        print("先跑 py -3.13 tools/download_models.py")
        return False
    return True


def run_smoke(path):
    img = read_image(path)
    if img is None:
        print(f"读不到图：{path}")
        return 1
    h, w = img.shape[:2]
    print(f"图片 {path.name}  {w}×{h}")

    det = make_detector(w, h)
    rec = cv2.FaceRecognizerSF.create(ascii_path(REC_MODEL), "")
    aligned, feat, n = embed(img, det, rec)
    if feat is None:
        print("没检出人脸。")
        return 1

    print(f"检出 {n} 张脸，取最大的一张")
    print(f"对齐后 {aligned.shape[1]}×{aligned.shape[0]}   特征维度 {feat.shape[0]}")
    print(f"特征范数 {np.linalg.norm(feat):.4f}（未归一化，比对前要自己归一化）")

    _, faces = (det.setInputSize((w, h)), det.detect(img))[1]
    annotated = img.copy()
    for f in faces:
        x, y, fw, fh = f[:4].astype(int)
        cv2.rectangle(annotated, (x, y), (x + fw, y + fh), (0, 200, 0), 3)
        for i in range(5):
            cx, cy = int(f[4 + 2 * i]), int(f[5 + 2 * i])
            cv2.circle(annotated, (cx, cy), 3, (0, 0, 255), -1)
    out = ROOT / "outputs" / "smoke_detected.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    # cv2.imwrite 在中文路径上会静默失败（返回 False 不抛异常），先编码再写
    ok, buf = cv2.imencode(".jpg", annotated)
    if not ok:
        print("编码失败")
        return 1
    out.write_bytes(buf.tobytes())
    print(f"画框图 -> {out.relative_to(ROOT)}")
    return 0


def run_matrix(data_dir, out_dir, thr_floor):
    people = sorted(p for p in data_dir.iterdir() if p.is_dir() and not p.name.startswith("_"))
    if len(people) < 2:
        print(f"data/test 下只有 {len(people)} 个人，至少 2 个才能算异人分布。")
        print("建 data/test/张三/、data/test/李四/ … 每人放 3—5 张。")
        return 1

    det = make_detector(320, 240)
    rec = cv2.FaceRecognizerSF.create(ascii_path(REC_MODEL), "")

    feats, labels, skipped = [], [], 0
    for person in people:
        files = sorted(f for f in person.iterdir() if f.suffix.lower() in IMG_EXT)
        print(f"\n{person.name}: {len(files)} 张")
        for f in files:
            img = read_image(f)
            if img is None:
                print(f"  [跳过] {f.name} 读不了")
                skipped += 1
                continue
            _, feat, n = embed(img, det, rec)
            if feat is None:
                print(f"  [跳过] {f.name} 未检出人脸")
                skipped += 1
                continue
            feats.append(feat)
            labels.append(person.name)

    if len(feats) < 4:
        print("\n可用样本太少（<4），先把照片补齐。")
        return 1

    X = np.vstack(feats).astype(np.float32)
    X /= np.linalg.norm(X, axis=1, keepdims=True) + 1e-12
    S = X @ X.T
    labels = np.array(labels)

    intra, inter = [], []
    for i, j in combinations(range(len(labels)), 2):
        (intra if labels[i] == labels[j] else inter).append(S[i, j])
    intra, inter = np.array(intra), np.array(inter)

    out_dir.mkdir(parents=True, exist_ok=True)
    np.savez(out_dir / "embeddings.npz", X=X, labels=labels)

    print("\n" + "=" * 52)
    print(f"样本 {len(labels)}，其中跳过 {skipped}")
    print(f"同人 {len(intra)} 对：min {intra.min():.3f}  mean {intra.mean():.3f}  max {intra.max():.3f}")
    print(f"异人 {len(inter)} 对：min {inter.min():.3f}  mean {inter.mean():.3f}  max {inter.max():.3f}")

    lo, hi = inter.max(), intra.min()
    print(f"\n安全区间：{lo:.3f} < 阈值 < {hi:.3f}" + ("" if lo < hi else "   ← 重叠了"))
    if lo < hi:
        rec_thr = (lo + hi) / 2
        print(f"建议阈值 {rec_thr:.2f}（取中点；FAR 优先就往上挪）")
    else:
        rec_thr = None
        n_bad = int((inter >= intra.min()).sum())
        print(f"异人最高分 {lo:.3f} ≥ 同人最低分 {hi:.3f}，有 {n_bad} 对异人分数过高。")
        print("原因通常是图像质量太差，别急着调阈值——先改采集距离、光照、正脸程度。")

    if rec_thr is not None:
        far = float((inter >= rec_thr).mean())
        frr = float((intra < rec_thr).mean())
        print(f"该阈值下：误认率 {far:.1%}，重试率 {frr:.1%}")

    # 分组体检：某组组内最低分明显偏低，通常是那组混进了别人 / 图太糊 / 侧脸太狠
    print("\n每组组内最低分（正常应 > 0.45，低于 0.40 打 ?）")
    names = sorted(set(labels))
    for nm in names:
        idx = np.where(labels == nm)[0]
        if len(idx) < 2:
            print(f"  {nm:26} {len(idx)} 张   —— 只有一张，算不出组内相似度")
            continue
        block = S[np.ix_(idx, idx)]
        vals = block[np.triu_indices(len(idx), k=1)]
        flag = " ?" if vals.min() < 0.40 else ""
        print(f"  {nm:26} {len(idx)} 张   组内 min {vals.min():.3f}  mean {vals.mean():.3f}{flag}")

    # 最容易混的两个不同人，重点看这个
    print("\n最像的三对“不同人”（分越高越危险）")
    pairs = [(S[i, j], labels[i], labels[j]) for i, j in combinations(range(len(labels)), 2)
             if labels[i] != labels[j]]
    pairs.sort(reverse=True)
    for score, a, b in pairs[:3]:
        print(f"  {score:.3f}  {a}  ×  {b}")

    with open(out_dir / "similarity.csv", "w", encoding="utf-8-sig", newline="") as f:
        f.write("," + ",".join(f"p{i}" for i in range(len(labels))) + "\n")
        for i, row in enumerate(S):
            f.write(f"{labels[i]}_p{i}," + ",".join(f"{v:.3f}" for v in row) + "\n")
    print(f"\n矩阵 -> {(out_dir / 'similarity.csv').relative_to(ROOT)}")
    print(f"特征 -> {(out_dir / 'embeddings.npz').relative_to(ROOT)}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", type=Path, help="单张图冒烟测试")
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "test")
    ap.add_argument("--out", type=Path, default=ROOT / "outputs")
    ap.add_argument("--thr-floor", type=float, default=0.0)
    args = ap.parse_args()

    if not check_models():
        return 1
    if args.smoke:
        return run_smoke(args.smoke)
    return run_matrix(args.data, args.out, args.thr_floor)


if __name__ == "__main__":
    sys.exit(main())
