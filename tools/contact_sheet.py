#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 data/test 里每个人对齐后的 112×112 脸拼成一张图，肉眼查数据有没有串人。

用法：
    py -3.13 tools/contact_sheet.py
输出：
    outputs/contact_sheet.jpg
"""
import sys
from pathlib import Path

import cv2
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pc_pipeline import DET_MODEL, REC_MODEL, ascii_path, read_image  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CELL = 112
PAD = 6
LABEL_H = 18
COLS = 5

sys.stdout.reconfigure(encoding="utf-8")


def load_font(size=13):
    """PIL 自带的默认字体没有中文字形，中文名会渲染成方框。优先用系统雅黑。"""
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "simsun.ttc"):
        p = Path("C:/Windows/Fonts") / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                continue
    return ImageFont.load_default()


def main():
    data = ROOT / "data" / "test"
    people = sorted(p for p in data.iterdir() if p.is_dir() and not p.name.startswith("_"))
    if not people:
        print("data/test 下没有人物文件夹。")
        return 1

    det = cv2.FaceDetectorYN.create(ascii_path(DET_MODEL), "", (320, 240), 0.6, 0.3, 500)
    rec = cv2.FaceRecognizerSF.create(ascii_path(REC_MODEL), "")

    rows = []
    for person in people:
        files = sorted(f for f in person.iterdir()
                       if f.suffix.lower() in {".jpg", ".jpeg", ".png", ".bmp"})
        crops = []
        for f in files[:COLS]:
            img = read_image(f)
            if img is None:
                continue
            h, w = img.shape[:2]
            det.setInputSize((w, h))
            _, faces = det.detect(img)
            if faces is None or len(faces) == 0:
                continue
            faces = sorted(faces, key=lambda x: x[2] * x[3], reverse=True)
            crops.append(rec.alignCrop(img, faces[0]))
        if crops:
            rows.append((person.name, crops))

    if not rows:
        print("一张脸都没对齐出来。")
        return 1

    W = COLS * (CELL + PAD) + PAD
    H = len(rows) * (CELL + LABEL_H + PAD) + PAD
    sheet = Image.new("RGB", (W, H), (245, 246, 248))
    draw = ImageDraw.Draw(sheet)
    font = load_font()

    for r, (name, crops) in enumerate(rows):
        y = PAD + r * (CELL + LABEL_H + PAD)
        draw.text((PAD, y + 2), f"{name}  ({len(crops)})", fill=(30, 40, 60), font=font)
        cy = y + LABEL_H
        for c, crop in enumerate(crops):
            x = PAD + c * (CELL + PAD)
            rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
            sheet.paste(Image.fromarray(rgb), (x, cy))

    out = ROOT / "outputs" / "contact_sheet.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=92)
    print(f"{len(rows)} 人 -> {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
