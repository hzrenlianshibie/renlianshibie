# -*- coding: utf-8 -*-
"""把代码传到服务器。在本机（Windows）跑。

用法：
    py -3.13 deploy/upload.ps1 不方便，直接跑这个：
    py -3.13 deploy/upload.py root@1.2.3.4
    py -3.13 deploy/upload.py root@1.2.3.4 --port 2222

要求本机有 scp（Windows 10 以后自带，PowerShell 里 `scp -V` 能验证）。

传什么：server/ tools/ tests/ deploy/ requirements.txt models/
不传什么：attendance.db（测试数据）、faces_db.json（人脸特征）、outputs/、.git/、__pycache__
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ITEMS = ["server", "tools", "tests", "deploy", "models", "requirements.txt", "README.md"]
EXCLUDE_DIRS = {"__pycache__", "build", ".git"}


def check_scp():
    try:
        subprocess.run(["scp", "-V"], capture_output=True, timeout=10)
        return True
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", help="user@host，例如 root@1.2.3.4")
    ap.add_argument("--port", default="22")
    ap.add_argument("--dest", default="/opt/attendance")
    args = ap.parse_args()

    if not check_scp():
        print("找不到 scp。Windows 10 以后自带；没有就用 WinSCP 手动传。")
        return 2

    missing = [i for i in ITEMS if not (ROOT / i).exists()]
    if missing:
        print(f"缺文件：{missing}")
        return 2

    print(f"→ 传到 {args.target}:{args.dest}")

    # 先建目录
    subprocess.run(["ssh", "-p", args.port, args.target, f"mkdir -p {args.dest}"], check=True)

    # 目录逐个传（scp -r 不能按目录名排除，所以先清理已知垃圾）
    for item in ITEMS:
        src = ROOT / item
        if src.is_dir():
            for junk in EXCLUDE_DIRS:
                for p in src.rglob(junk):
                    if p.is_dir():
                        print(f"  跳过 {p.relative_to(ROOT)}")
        print(f"  传 {item} ...")
        subprocess.run(["scp", "-r", "-P", args.port, str(src), f"{args.target}:{args.dest}/"],
                       check=True)

    print("\n传完。接下来在服务器上跑：")
    print(f"  ssh -p {args.port} {args.target}")
    print(f"  sudo bash {args.dest}/deploy/install.sh")
    return 0


if __name__ == "__main__":
    sys.exit(main())
