#!/usr/bin/env python3
"""Install or verify pinned translation and document recognition models."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = json.loads((HERE / "models.json").read_text(encoding="utf-8"))
DEFAULT = Path(os.getenv("PAPERFLOW_MODELS", HERE.parent / ".models"))


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(item: dict, tmp: Path) -> None:
    cmd = [
        "curl",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "--fail",
        "--location",
        "--silent",
        "--show-error",
        "--connect-timeout",
        "20",
        "--max-time",
        "7200",
        "--retry",
        "3",
        "--retry-delay",
        "3",
        "--max-filesize",
        str(item["size"]),
        "--output",
        str(tmp),
        item["url"],
    ]
    resume = tmp.is_file() and 0 < tmp.stat().st_size < item["size"]
    if resume:
        result = subprocess.run([*cmd, "--continue-at", "-"], check=False)
        if result.returncode == 0:
            return
        if result.returncode not in {33, 36}:
            raise RuntimeError(f"断点下载失败，curl 返回 {result.returncode}。")
    subprocess.run(cmd, check=True)


def install(root: Path, name: str, verify: bool) -> bool:
    item = MANIFEST[name]
    dest = root / name
    try:
        if (
            dest.is_file()
            and dest.stat().st_size == item["size"]
            and digest(dest) == item["sha256"]
        ):
            print(f"校验通过  {name}", flush=True)
            return True
        if verify:
            raise RuntimeError("不存在或校验不通过")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        print(f"下载  {name}  ({item['size'] / 1024**2:.1f} MiB)", flush=True)
        if not (
            tmp.is_file() and tmp.stat().st_size == item["size"] and digest(tmp) == item["sha256"]
        ):
            download(item, tmp)
        if tmp.stat().st_size != item["size"] or digest(tmp) != item["sha256"]:
            raise RuntimeError("校验不通过，请检查来源或重新下载。")
        tmp.replace(dest)
        print(f"已安装  {name}", flush=True)
        return True
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"{name} 失败  {exc}", file=sys.stderr)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description="下载并校验 PaperFlow 模型。默认包含 OPUS-MT、版面、文字和公式识别。"
    )
    parser.add_argument("--hy", action="store_true", help="同时下载 HY-MT 1.8B Q4_K_M，约 1.1 GB")
    parser.add_argument("--hy7", action="store_true", help="同时下载 HY-MT 7B Q4_K_M，约 4.6 GB")
    parser.add_argument("--verify", action="store_true", help="只读校验，完全离线")
    parser.add_argument(
        "--dir", type=Path, default=DEFAULT, help="模型目录，默认为项目下的 .models"
    )
    parser.add_argument(
        "--only", choices=["mt", "layout", "ocr", "mfr", "mfd", "hy"], help="只处理指定分组"
    )
    args = parser.parse_args()
    if not args.verify and not shutil.which("curl"):
        parser.error("下载模型需要 curl。")
    if args.only == "hy" and not (args.hy or args.hy7):
        parser.error("请选择 --hy 或 --hy7。")
    files = []
    for name in MANIFEST:
        if args.only and name.split("/", 1)[0] != args.only:
            continue
        if name.startswith("hy/"):
            if not (args.hy or args.hy7):
                continue
            if name == "hy/mt.gguf" and not args.hy:
                continue
            if name == "hy/mt7.gguf" and not args.hy7:
                continue
        files.append(name)
    if args.hy or args.hy7:
        print(
            "使用 HY-MT 请先查看腾讯许可及适用地域 https://huggingface.co/tencent/HY-MT1.5-7B-GGUF/blob/main/License.txt"
        )
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda name: install(args.dir, name, args.verify), files))
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
