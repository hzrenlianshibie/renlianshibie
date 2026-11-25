# -*- coding: utf-8 -*-
"""识别后端：本地 SFace（兜底）或云端商用 API（乙填）。

设计原则：服务端只依赖一个统一函数 recognize(bytes) -> dict，
谁在下面算，上层不知道。这样乙接完 API，一行环境变量就能切过去，
接口、数据库、网页一行都不用改。

切换方式：
    默认                         本地 SFace（models/ 里那两个 onnx）
    set FACE_BACKEND=cloud       走云端，需要再配 CLOUD_API_URL 和 CLOUD_API_KEY
"""
import json
import os
import shutil
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("FACE_DB") or (ROOT / "tools" / "faces_db.json"))
DET_MODEL = ROOT / "models" / "face_detection_yunet_2023mar.onnx"
REC_MODEL = ROOT / "models" / "face_recognition_sface_2021dec.onnx"

# 阈值：本机摄像头实测同人 0.70—0.90，取 0.55 留余量。
# 换摄像头/换板子必须重标，这个数不能跨设备搬。
THRESHOLD = float(os.environ.get("RECOG_THRESHOLD", "0.55"))

# 距离门限：人脸框宽度（像素）低于这个数就判 too_far，不记账（契约 §9.8）。
# 110 来自实测：VGA 下人脸够 110 px，同人分数才稳定在 0.70—0.90。
MIN_FACE_WIDTH = float(os.environ.get("MIN_FACE_WIDTH", "110"))

_det = None
_rec = None
_cache = {"mtime": -1.0, "db": {}}


def _ascii(p):
    """OpenCV 的 ONNX 读取器打不开中文路径。"""
    p = Path(p)
    if str(p).isascii():
        return str(p)
    cache = Path(tempfile.gettempdir()) / "dsh_face_models"
    cache.mkdir(parents=True, exist_ok=True)
    dst = cache / p.name
    if not dst.exists() or dst.stat().st_size != p.stat().st_size:
        shutil.copyfile(p, dst)
    return str(dst)


def _models():
    global _det, _rec
    if _det is None:
        import cv2

        _det = cv2.FaceDetectorYN.create(_ascii(DET_MODEL), "", (640, 480), 0.7, 0.3, 500)
        _rec = cv2.FaceRecognizerSF.create(_ascii(REC_MODEL), "")
    return _det, _rec


def _db():
    """人脸库，按文件修改时间缓存，demo 里新录一个人不用重启服务。"""
    if not DB_PATH.exists():
        return {}
    mtime = DB_PATH.stat().st_mtime
    if mtime != _cache["mtime"]:
        raw = json.loads(DB_PATH.read_text(encoding="utf-8"))
        _cache["db"] = {name: [np.asarray(f, dtype=np.float64) for f in feats]
                        for name, feats in raw.items()}
        _cache["mtime"] = mtime
    return _cache["db"]


def _embed(img_bytes):
    """一帧图 → (128 维特征, 人脸框宽度)；没检测到脸返回 (None, 0)。

    宽度是给"距离门限"用的：离得远的人脸小，分数不可信，宁可拒掉。
    """
    import cv2

    buf = np.frombuffer(img_bytes, dtype=np.uint8)
    img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    if img is None:
        return None, 0

    det, rec = _models()
    h, w = img.shape[:2]
    det.setInputSize((w, h))
    _, faces = det.detect(img)
    if faces is None or len(faces) == 0:
        return None, 0

    face = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)[0]
    aligned = rec.alignCrop(img, face)
    return rec.feature(aligned).flatten().astype(np.float64), float(face[2])


def _cosine(a, b):
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


# ---------------------------------------------------------------- 本地后端
def _recognize_local(img_bytes):
    feat, face_w = _embed(img_bytes)
    if feat is None:
        return {"name": None, "similarity": 0.0, "reason": "no_face", "backend": "local"}

    best_name, best_score = None, 0.0
    for name, feats in _db().items():
        score = max(_cosine(feat, f) for f in feats)
        if score > best_score:
            best_name, best_score = name, score

    # 距离门限：脸太小就当没认出来（契约 §9.8），不记账
    if face_w < MIN_FACE_WIDTH:
        return {"name": None, "similarity": round(best_score, 3), "reason": "too_far",
                "face_w": round(face_w), "backend": "local"}

    if best_score < THRESHOLD:
        return {"name": None, "similarity": round(best_score, 3),
                "reason": "no_match", "face_w": round(face_w), "backend": "local"}
    return {"name": best_name, "similarity": round(best_score, 3),
            "face_w": round(face_w), "backend": "local"}


# ---------------------------------------------------------------- 云端后端
def _recognize_cloud(img_bytes):
    """乙在这里接商用 API。

    需要做三件事：
        1. 用 CLOUD_API_KEY 签名（各家算法不同，百度是 AK/SK 换 access_token，腾讯是 TC3-HMAC-SHA256）
        2. 调 1:N 搜索接口，传图片 + 人脸库组名
        3. 把返回的姓名和分数映射成下面这个 dict

    在接进来之前，直接抛错比静默失败好——至少日志里能看见“云端没配”。
    """
    url = os.environ.get("CLOUD_API_URL")
    if not url:
        raise RuntimeError("FACE_BACKEND=cloud 但没配 CLOUD_API_URL，先看 docs/api.md 的接入说明")
    raise NotImplementedError(f"云端识别还没接：{url}")


# ---------------------------------------------------------------- 对外
def recognize(img_bytes):
    backend = os.environ.get("FACE_BACKEND", "local").lower()
    if backend == "cloud":
        return _recognize_cloud(img_bytes)
    return _recognize_local(img_bytes)


def enroll(img_bytes, name, frames=1):
    """把一张图（或几帧）加进本地库。网页注册和 demo 录入都走这里。"""
    feat, _face_w = _embed(img_bytes)
    if feat is None:
        return False, "没检测到人脸"

    db = dict(_db())
    db.setdefault(name, [])
    db[name] = list(db[name]) + [feat]

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    DB_PATH.write_text(
        json.dumps({k: [f.tolist() for f in v] for k, v in db.items()}, ensure_ascii=False),
        encoding="utf-8")
    _cache["mtime"] = -1.0
    return True, f"已加入「{name}」，现在共 {len(db)} 人"


def people():
    return list(_db().keys())
