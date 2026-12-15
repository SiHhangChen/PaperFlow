"""Compare two independently parsed LaTeX projects without running TeX or a model."""

from __future__ import annotations

import hashlib
import tempfile
from collections import Counter
from pathlib import Path

from .core import PaperError
from .inputs import read_tex, unpack
from .latex import compatible_template, parse_project

KINDS = {
    "math": "行内公式",
    "formula": "独立公式",
    "ref": "交叉引用",
    "cite": "文献引用",
    "table": "表格",
    "figure": "插图命令",
    "url": "网址",
    "code": "行内代码",
}


def _extract(root: Path, main: str):
    paper = parse_project(root, root.name, None, main)
    files = {name: read_tex(root / name) for name in paper.metadata["files"]}
    items, lines = [], []
    for block in paper.blocks:
        if block.kind in {"table", "figure", "formula"}:
            raw = files[block.file][block.start : block.end]
            items.append((block.file, block.kind, raw))
            lines.append(block.line)
        for token in block.tokens:
            if token.kind in KINDS:
                items.append((block.file, token.kind, token.raw))
                lines.append(block.line)
    assets = {}
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if name not in files and path.is_file():
            with path.open("rb") as stream:
                assets[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return paper.main, set(files), items, lines, assets


def compare(source: Path, translated: Path, main: str = "") -> tuple[dict[str, int], list[str]]:
    """Compare literals in reading order, including duplicate occurrences and asset bytes."""
    source, translated = source.expanduser(), translated.expanduser()
    if translated.is_dir() and (translated / "project.zip").is_file():
        translated = translated / "project.zip"
    if not source.exists() or not translated.exists():
        raise PaperError("找不到原始工程或译后工程。")
    issues = []
    with tempfile.TemporaryDirectory(prefix="paperflow-verify-") as temp:
        a, b = Path(temp) / "original", Path(temp) / "translated"
        unpack(source.resolve(), source.name, a)
        unpack(translated.resolve(), translated.name, b)
        entry, files, before, lines, assets = _extract(a, main)
        if not (b / entry).exists() and translated.suffix.lower() in {".tex", ".ltx", ".latex"}:
            # Two single-file inputs can have different filenames.
            single = list(b.glob("*"))
            if len(single) == 1 and single[0].is_file() and Path(entry).parent == Path("."):
                single[0].rename(b / entry)
        _, other_files, after, _, other_assets = _extract(b, entry)
        if files != other_files:
            issues.append(
                "入口引用的子文件不同，涉及 " + "、".join(sorted(files ^ other_files)[:5])
            )
        counts = Counter(key for _, key, _ in before)
        totals = {name: counts[key] for key, name in KINDS.items() if counts[key]}
        totals["资源文件"] = len(assets)
        if before != after:
            lost = Counter(before) - Counter(after)
            added = Counter(after) - Counter(before)
            if not lost and not added:
                issues.append("受保护内容的排列顺序改变。")
            else:
                for kind, label in KINDS.items():
                    x = sum(n for (_, k, _), n in lost.items() if k == kind)
                    y = sum(n for (_, k, _), n in added.items() if k == kind)
                    if x or y:
                        hint = next(
                            (
                                f"。请从原文 {item[0]} 第 {lines[i]} 行附近核对"
                                for i, item in enumerate(before)
                                if item[1] == kind and item in lost
                            ),
                            "",
                        )
                        issues.append(f"{label}减少 {x} 处，新增 {y} 处" + hint)
        changed = sorted(
            name
            for name in assets.keys() | other_assets.keys()
            if assets.get(name) != other_assets.get(name)
        )
        adapted = [
            name
            for name in changed
            if name in assets
            and name in other_assets
            and Path(name).suffix.lower() in {".sty", ".cls"}
            and (a / name).stat().st_size <= 8 * 1024**2
            and hashlib.sha256(compatible_template((a / name).read_bytes())).hexdigest()
            == other_assets[name]
        ]
        if adapted:
            totals["兼容适配模板"] = len(adapted)
            changed = sorted(set(changed) - set(adapted))
        if changed:
            issues.append(f"{len(changed)} 个资源文件发生变化，涉及 " + "、".join(changed[:5]))
        return totals, issues
