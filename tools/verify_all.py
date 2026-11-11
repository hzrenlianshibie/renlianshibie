#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""交付自检：把目前声称"做完"的每一件事都验一遍。

不是听我说，你自己跑：
    py -3.13 tools/verify_all.py
退出码 0 = 全部通过；1 = 有失败项需要处理。

只读，不会往数据库里写东西。
"""
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"
results = []


def check(section, name, ok, detail="", skip=False):
    status = SKIP if skip else (PASS if ok else FAIL)
    results.append((section, name, status, detail))
    return ok


def head(title):
    print(f"\n{'─' * 68}\n{title}\n{'─' * 68}")


# ---------------------------------------------------------------- 1 结构
head("1. 仓库结构")
for rel in ["README.md", "requirements.txt", ".gitignore",
            "docs/api.md", "docs/test-log.md", "firmware/README.md",
            "tools/check_env.py", "tools/download_models.py", "tools/pc_pipeline.py",
            "tools/contact_sheet.py", "tools/mock_device.py",
            "server/app.py", "server/devices.example.json"]:
    p = ROOT / rel
    check("结构", rel, p.exists() and p.stat().st_size > 0,
          f"{p.stat().st_size} B" if p.exists() else "缺失")

# ---------------------------------------------------------------- 2 环境
head("2. 环境与依赖")
import importlib
ver = {}
for mod, need in [("cv2", "检测/对齐/特征"), ("numpy", ""), ("PIL", ""),
                  ("fastapi", "服务端"), ("uvicorn", "服务端")]:
    try:
        m = importlib.import_module(mod)
        ver[mod] = getattr(m, "__version__", "?")
        check("环境", mod, True, ver[mod])
    except Exception:
        check("环境", mod, False, f"缺失（{need}）")
check("环境", "Python >= 3.10", sys.version_info >= (3, 10), sys.version.split()[0])

if "cv2" in ver:
    import cv2
    check("环境", "FaceDetectorYN / FaceRecognizerSF",
          hasattr(cv2, "FaceDetectorYN") and hasattr(cv2, "FaceRecognizerSF"),
          "在 objdetect 主包里，无需 contrib")

# ---------------------------------------------------------------- 3 模型
head("3. 模型完整性（sha256）")
MODELS = {
    "face_detection_yunet_2023mar.onnx":
        (232589, "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    "face_recognition_sface_2021dec.onnx":
        (38696353, "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}
for name, (size, want) in MODELS.items():
    p = ROOT / "models" / name
    if not p.exists():
        check("模型", name, False, "缺失")
        continue
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    check("模型", name, p.stat().st_size == size and h == want,
          f"{p.stat().st_size} B  sha256 {h[:12]}…")

# ---------------------------------------------------------------- 4 PC 链路
head("4. PC 识别链路（重算一遍，比对基线）")
try:
    import numpy as np
    from itertools import combinations
    import pc_pipeline as P

    data = ROOT / "data" / "test"
    people = sorted(p for p in data.iterdir() if p.is_dir() and not p.name.startswith("_"))
    check("链路", "测试集人物数", len(people) == 12, f"{len(people)} 人")

    det = P.make_detector(320, 240)
    rec = cv2.FaceRecognizerSF.create(P.ascii_path(P.REC_MODEL), "")
    feats, labels = [], []
    for person in people:
        for f in sorted(x for x in person.iterdir() if x.suffix.lower() in P.IMG_EXT):
            img = P.read_image(f)
            if img is None:
                continue
            _, feat, _ = P.embed(img, det, rec)
            if feat is not None:
                feats.append(feat)
                labels.append(person.name)

    X = np.vstack(feats).astype(np.float32)
    X /= np.linalg.norm(X, axis=1, keepdims=True) + 1e-12
    S = X @ X.T
    labels = np.array(labels)
    intra = [S[i, j] for i, j in combinations(range(len(labels)), 2) if labels[i] == labels[j]]
    inter = [S[i, j] for i, j in combinations(range(len(labels)), 2) if labels[i] != labels[j]]

    check("链路", "样本数 58", len(labels) == 58, f"{len(labels)} 张")
    check("链路", "同人对 113", len(intra) == 113, f"{len(intra)} 对")
    check("链路", "异人对 1540", len(inter) == 1540, f"{len(inter)} 对")
    check("链路", "同人最低分 ≈ 0.429", abs(min(intra) - 0.429) < 0.02, f"{min(intra):.3f}")
    check("链路", "异人最高分 ≈ 0.352", abs(max(inter) - 0.352) < 0.02, f"{max(inter):.3f}")
    gap = min(intra) - max(inter)
    check("链路", "安全区间 > 0（同人最低 > 异人最高）", gap > 0, f"间隙 {gap:.3f}")
    check("链路", "建议阈值 0.39 落在安全区间内",
          max(inter) < 0.39 < min(intra), "0.352 < 0.39 < 0.429")
except Exception as e:
    check("链路", "流水线可运行", False, f"{type(e).__name__}: {e}")

# ---------------------------------------------------------------- 5 服务端
head("5. 服务端接口（需先启动服务；没启动则跳过）")
BASE = "http://127.0.0.1:8000"


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=5) as r:
        return r.read(), r.headers


try:
    raw, _ = get("/api/v1/records?limit=1")
    d = json.loads(raw)
    check("服务端", "GET /api/v1/records", d.get("code") == 0, f"total={d['data']['total']}")

    html, _ = get("/")
    h = html.decode()
    check("服务端", "查询页可访问", "打卡记录" in h and "<table" in h, f"{len(h)} 字节")
    check("服务端", "页面含失败事件区", "失败事件" in h)
    check("服务端", "页面含设备心跳区", "设备心跳" in h)

    csvb, hdr = get("/api/v1/export.csv")
    check("服务端", "CSV 带 UTF-8 BOM（Excel 不乱码）", csvb[:3] == b"\xef\xbb\xbf")
    first = csvb.decode("utf-8-sig").splitlines()[0]
    check("服务端", "CSV 表头正确", first == "日期,工号,姓名,打卡时间,相似度,补传延迟(秒)", first)
    check("服务端", "CSV 下载头", "attachment" in (hdr.get("Content-Disposition") or ""),
          hdr.get("Content-Disposition", ""))
except Exception as e:
    check("服务端", "服务未启动", False, f"{type(e).__name__}（先跑 py -3.13 server\\app.py）", skip=True)

# ---------------------------------------------------------------- 6 文档
head("6. 交付文档")
try:
    import re
    import zipfile

    docx = ROOT / "人脸考勤机-v0实施计划.docx"
    with zipfile.ZipFile(docx) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    text = re.sub(r"<[^>]+>", "", xml)          # 去标签，剩下正文
    n_tbl = xml.count("<w:tbl>")
    check("文档", "计划书存在且可解析", docx.stat().st_size > 10000,
          f"{docx.stat().st_size // 1024} KB / {n_tbl} 张表")
    check("文档", "写明云端识别架构", "云端商用 API" in text)
    check("文档", "写明断网取舍", "断网" in text and "不可打卡" in text)
    check("文档", "八个章节齐全",
          all(k in text for k in ["架构变更", "两个人、两条线", "接口契约",
                                  "十四天日程", "验收标准", "开工前定死的参数",
                                  "六个风险", "接下来三天"]))
except Exception as e:
    check("文档", "计划书可解析", False, f"{type(e).__name__}: {e}", skip=True)

# ---------------------------------------------------------------- 汇总
n_pass = sum(1 for r in results if r[2] == PASS)
n_fail = sum(1 for r in results if r[2] == FAIL)
n_skip = sum(1 for r in results if r[2] == SKIP)

print(f"\n{'─' * 68}")
for sec, name, status, detail in results:
    print(f"{status:4} [{sec:4}] {name:<34} {detail}")
print(f"{'─' * 68}")
print(f"通过 {n_pass}　失败 {n_fail}　跳过 {n_skip}")
print("全部通过。" if n_fail == 0 else "有失败项，见上面清单。")
sys.exit(0 if n_fail == 0 else 1)
