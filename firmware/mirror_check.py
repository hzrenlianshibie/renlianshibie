# -*- coding: utf-8 -*-
"""检查镜像目录是不是真的更新了。

为什么要这个：11/19 之前 build.cmd 里的 robocopy 因为路径结尾反斜杠静默失败，
镜像目录里一直是 11/11 的旧文件，于是「编译通过」了四次，编的全是旧代码。
robocopy 的退出码看不出这件事，只能比对文件。

用法（build.cmd 会自动调用）：
    py -3.13 firmware/mirror_check.py <源码目录> <镜像目录>
"""
import sys
from pathlib import Path

SKIP_DIRS = {"build", ".git", "__pycache__", ".dsh-office"}
# 只关心真正参与编译的输入。.md、本脚本自己都不算——
# 否则改一行文档就会让"产物比源码旧"误报。
BUILD_SUFFIX = {".c", ".h", ".cpp", ".hpp", ".txt", ".yml", ".yaml"}


def collect(root: Path):
    out = {}
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.suffix not in BUILD_SUFFIX and not p.name.startswith("sdkconfig.defaults"):
            continue
        out[str(p.relative_to(root))] = p
    return out


def main():
    argv = [a for a in sys.argv[1:]]
    bin_path = None
    if "--bin" in argv:
        i = argv.index("--bin")
        bin_path = Path(argv[i + 1]).resolve()
        del argv[i:i + 2]

    if len(argv) != 2:
        print("用法: mirror_check.py <源码目录> <镜像目录> [--bin <产物路径>]")
        return 2

    src = Path(argv[0]).resolve()
    dst = Path(argv[1]).resolve()

    if not dst.exists():
        print(f"镜像目录不存在: {dst}")
        return 1

    src_files = collect(src)
    missing, stale, extra = [], [], []

    for rel, sp in src_files.items():
        dp = dst / rel
        if not dp.exists():
            missing.append(rel)
            continue
        if dp.stat().st_size != sp.stat().st_size or \
           int(dp.stat().st_mtime) < int(sp.stat().st_mtime):
            stale.append(rel)

    dst_files = collect(dst)
    for rel in dst_files:
        if rel not in src_files:
            extra.append(rel)

    if missing or stale:
        print("镜像没跟上，这次编译会编旧代码：")
        for rel in missing:
            print(f"  缺失  {rel}")
        for rel in stale:
            print(f"  过期  {rel}")
        return 1

    print(f"镜像已同步：{len(src_files)} 个源文件，"
          f"最新修改 {max(p.stat().st_mtime for p in src_files.values()):.0f}")
    if extra:
        print(f"（镜像里多出 {len(extra)} 个文件，通常是删掉的旧文件，不影响）")

    if bin_path is not None:
        if not bin_path.exists():
            print(f"产物不存在: {bin_path}")
            return 1
        newest_src = max(p.stat().st_mtime for p in src_files.values())
        if bin_path.stat().st_mtime < newest_src:
            print(f"产物比源码旧，这次没有真正重新链接: {bin_path.name}")
            return 1
        print(f"产物是新的：{bin_path.name} {bin_path.stat().st_size} 字节")
    return 0


if __name__ == "__main__":
    sys.exit(main())
