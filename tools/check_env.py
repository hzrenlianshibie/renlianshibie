#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""环境自检：跑一遍就知道还缺什么。

用法：
    py -3.13 tools/check_env.py
退出码 0 = 全绿（模型缺失也会提示，但不阻塞服务端开发）。
"""
import importlib
import platform
import sqlite3
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = {
    "face_detection_yunet_2023mar.onnx": 232589,
    "face_recognition_sface_2021dec.onnx": 38696353,
}

ok_mark, bad, warn = "[OK]  ", "  ", "  "

rows = []
fail = 0


def add(status, name, detail):
    global fail
    rows.append((status, name, detail))
    if status == bad:
        fail += 1


# python
v = sys.version_info
add(ok_mark if v >= (3, 10) else bad, "Python",
    f"{platform.python_version()}  ({sys.executable})")

# 依赖
for mod, need in [("cv2", "检测/对齐/特征"), ("numpy", "数值"), ("PIL", "读图")]:
    try:
        m = importlib.import_module(mod)
        add(ok_mark, mod, getattr(m, "__version__", ""))
    except Exception:
        add(bad, mod, f"缺失（{need}）")

# cv2 是否带人脸模块（4.5.4+ 在 objdetect 主包里，不需要 contrib）
try:
    import cv2

    has = all(hasattr(cv2, n) for n in ("FaceDetectorYN", "FaceRecognizerSF"))
    add(ok_mark if has else bad, "cv2 人脸模块",
        "FaceDetectorYN + FaceRecognizerSF 可用" if has else "缺 FaceDetectorYN/FaceRecognizerSF")
except Exception as e:
    add(bad, "cv2 人脸模块", str(e))

# 服务端依赖
for mod in ("fastapi", "uvicorn"):
    try:
        m = importlib.import_module(mod)
        add(ok_mark, mod, getattr(m, "__version__", ""))
    except Exception:
        add(bad, mod, "缺失，pip install -r requirements.txt")

# sqlite
add(ok_mark, "sqlite3", sqlite3.sqlite_version)

# 模型
for name, want_size in MODELS.items():
    p = ROOT / "models" / name
    if p.exists() and p.stat().st_size == want_size:
        add(ok_mark, name, f"{p.stat().st_size / 1e6:.2f} MB")
    elif p.exists():
        add(bad, name, f"大小不对（{p.stat().st_size} B，应为 {want_size} B），删掉重下")
    else:
        add(warn, name, "缺失，跑 tools/download_models.py")

# 目录
for d in ("firmware", "server", "tools", "data/test", "models", "docs"):
    add(ok_mark if (ROOT / d).is_dir() else bad, d + "/", "存在" if (ROOT / d).is_dir() else "缺失")

def dwidth(s):
    """中日韩字符占两格，按显示宽度对齐才不会歪。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)


width = max(dwidth(r[1]) for r in rows)
print("=" * (width + 26))
for status, name, detail in rows:
    pad = " " * (width - dwidth(name))
    print(f"{status}{name}{pad}  {detail}")
print("=" * (width + 26))

if fail:
    print(f"\n还有 {fail} 项没就绪，按上面提示补。")
else:
    print("\n环境就绪。" + (" 模型齐了，可以跑 tools/pc_pipeline.py。" if all(
        (ROOT / "models" / n).exists() for n in MODELS) else " 只差模型，服务端开发不受影响。"))

sys.exit(0 if fail == 0 else 1)
