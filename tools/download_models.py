#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""拉取 PC 参考链路要用的两个模型。

OpenCV 不随包分发 YuNet / SFace 的 onnx，必须单独下载。

国内直连 GitHub 基本不通（raw.githubusercontent 会被重置连接），所以默认走 HuggingFace
镜像：OpenCV 官方在 HF 上有 opencv/face_detection_yunet 和 opencv/face_recognition_sface
两个仓库，文件与 GitHub 上完全一致，下载后按 sha256 校验。

用法：
    py -3.13 tools/download_models.py
    py -3.13 tools/download_models.py --only yunet
"""
import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "models"

HF = "https://hf-mirror.com"
HF_FALLBACK = "https://huggingface.co"

FILES = {
    "yunet": {
        "name": "face_detection_yunet_2023mar.onnx",
        "repo": "opencv/face_detection_yunet",
        "size": 232589,
        "sha256": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    },
    "sface": {
        "name": "face_recognition_sface_2021dec.onnx",
        "repo": "opencv/face_recognition_sface",
        "size": 38696353,
        "sha256": "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    },
}


def urls_for(repo, name):
    path = f"{repo}/resolve/main/{name}"
    return [f"{HF}/{path}", f"{HF_FALLBACK}/{path}"]


def fetch(url, dest, want_size):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    h = hashlib.sha256()
    got = 0
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if want_size:
                print(f"\r    {got / 1e6:6.2f} / {want_size / 1e6:.2f} MB  {got * 100 // want_size:3d}%", end="")
    print()
    return got, h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=list(FILES) + ["all"], default="all")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    targets = FILES if args.only == "all" else {args.only: FILES[args.only]}
    failed = []

    for key, meta in targets.items():
        dest = OUT / meta["name"]
        if dest.exists() and dest.stat().st_size == meta["size"]:
            print(f"[跳过] {meta['name']} 已存在且大小正确")
            continue

        print(f"\n[下载] {meta['name']}（{meta['size'] / 1e6:.2f} MB）")
        for url in urls_for(meta["repo"], meta["name"]):
            host = url.split("/")[2]
            print(f"  试 {host} ...")
            try:
                got, sha = fetch(url, dest, meta["size"])
            except Exception as e:
                print(f"  失败：{type(e).__name__}: {e}")
                if dest.exists():
                    dest.unlink()
                continue

            if got != meta["size"]:
                print(f"  大小不对：{got} != {meta['size']}")
                dest.unlink()
                continue
            if sha != meta["sha256"]:
                print(f"  sha256 不匹配：{sha}")
                dest.unlink()
                continue
            print("  sha256 校验通过")
            print(f"  成功 -> {dest}")
            break
        else:
            failed.append(meta["name"])
            print("  所有源都不通。")

    if failed:
        print(f"\n[失败] {', '.join(failed)}")
        print("  可让能上网的同学从 https://github.com/opencv/opencv_zoo 下好，"
              "文件放进 models/ 即可，文件名不能改。")
        return 1

    print("\n完成。跑 py -3.13 tools/check_env.py 复核。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
