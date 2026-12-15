"""Build a copied source tree in a private, network-free Linux namespace."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .core import ROOT, Document, PaperError
from .inputs import read_tex
from .latex import adapt_templates, xelatex_compatible

TINY = ROOT / ".tools/.TinyTeX"


def tex_bin() -> Path | None:
    if TINY.is_dir():
        candidates = sorted(TINY.glob("bin/*/xelatex"))
        if candidates:
            return candidates[0].parent
    binary = shutil.which("xelatex")
    return Path(binary).parent if binary else None


def available() -> bool:
    return bool(tex_bin() and shutil.which("bwrap") and shutil.which("prlimit"))


def sandbox(work: Path, rel: Path) -> list[str]:
    bindir = tex_bin()
    if not available():
        raise PaperError("PDF 编译需要 XeLaTeX、Bubblewrap 和 prlimit，可先下载译后源码。")
    cmd = [
        shutil.which("bwrap"),
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--tmpfs",
        "/tmp",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
    ]
    for path in [
        "/usr",
        "/lib",
        "/lib64",
        "/etc/fonts",
        "/var/cache/fontconfig",
        "/var/lib/texmf",
        "/etc/texmf",
        "/etc/alternatives",
        "/etc/papersize",
        "/etc/ld.so.cache",
        "/bin/sh",
    ]:
        if Path(path).exists():
            cmd.extend(["--ro-bind", path, path])
    if bindir.is_relative_to(TINY):
        cmd += ["--ro-bind", str(TINY), "/texlive"]
        bindir = Path("/texlive/bin") / bindir.name
    elif not bindir.is_relative_to("/usr"):
        raise PaperError("请将 TeX Live 安装在系统路径或项目的 .tools/.TinyTeX 中。")
    cmd.extend(["--bind", str(work), "/work", "--chdir", str(Path("/work") / rel)])
    for k, v in {
        "HOME": "/tmp",
        "PATH": f"{bindir}:/usr/bin",
        "LANG": "C.UTF-8",
        "openin_any": "p",
        "openout_any": "p",
        "shell_escape": "f",
        "TEXMFVAR": "/tmp/var",
        "TEXMFCONFIG": "/tmp/config",
        "TEXMFHOME": "/tmp/home",
        "max_print_line": "180",
    }.items():
        cmd += ["--setenv", k, v]
    return cmd + [
        "/usr/bin/prlimit",
        "--cpu=65",
        "--as=2684354560",
        "--fsize=134217728",
        "--nofile=256",
        "--",
    ]


def _small_file(path: Path) -> str:
    if not path.is_file() or path.is_symlink():
        return ""
    with path.open("rb") as f:
        return f.read(2_000_000).decode("utf-8", "replace")


def _aux_files(main: Path, root: Path) -> str:
    r"""Read the main .aux and bounded, project-local \include auxiliaries."""
    parts, seen, pending = [], set(), [main]
    remaining = 4_000_000
    while pending and remaining > 0 and len(seen) < 512:
        path = pending.pop().resolve()
        if path in seen or not path.is_relative_to(root) or path.suffix != ".aux":
            continue
        seen.add(path)
        text = _small_file(path)[:remaining]
        remaining -= len(text)
        parts.append(text)
        for name in re.findall(r"\\@input\{([^{}\0\n]{1,500}\.aux)\}", text):
            if len(pending) < 512:
                pending.append(main.parent / name)
    return "\n".join(parts)


def update_refs(doc: Document, aux: str) -> None:
    cites = dict(re.findall(r"\\bibcite\{([^{}]+)\}\{\{?([^{}]+)\}", aux))
    refs = dict(re.findall(r"\\newlabel\{([^{}]+)\}\{\{([^{}]+)\}", aux))
    equation_numbers = {}
    for key, index in doc.metadata.get("anchors", {}).items():
        if doc.blocks[index].kind == "formula" and key in refs:
            value = refs[key]
            if re.fullmatch(r"[\w.\-]{1,24}", value):
                equation_numbers.setdefault(index, []).append(f"({value})")
    for index, values in equation_numbers.items():
        doc.blocks[index].number = ", ".join(dict.fromkeys(values))
    for block in doc.blocks:
        if block.table:
            from .tables import resolve_labels

            resolve_labels(block.table, cites, refs)
        for tok in block.tokens:
            if tok.kind not in {"ref", "cite"}:
                continue
            keys = re.findall(r"\{([^{}]+)\}", tok.raw)
            if keys:
                mapping = cites if tok.kind == "cite" else refs
                tok.text = ", ".join(mapping.get(k.strip(), k.strip()) for k in keys[-1].split(","))


def compile_tex(
    folder: Path,
    main: str,
    dest: Path,
    log: Path,
    doc: Document | None = None,
    *,
    synctex: Path | None = None,
) -> None:
    """Use XeLaTeX in XDV mode. Run the PDF driver once, outside the LaTeX passes."""
    if not (folder / main).is_file():
        raise PaperError("找不到编译入口文件。")
    log.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=log.parent, prefix=".build-") as tmp:
        work = Path(tmp).resolve() / "source"
        shutil.copytree(folder, work)
        entry = work / main
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*\.(tex|ltx|latex)", entry.name, re.I):
            entry = entry.with_name("paperflow-main.tex")
            shutil.copyfile(work / main, entry)
        if doc is None or (doc.mode == "latex" and not doc.translated):
            adapt_templates(work)
            source_text = read_tex(entry)
            compatible = xelatex_compatible(source_text)
            if compatible != source_text:
                entry.write_text(compatible, encoding="utf-8")
        box = sandbox(work, entry.parent.relative_to(work))

        def run(command: list[str], required=True) -> str:
            with tempfile.TemporaryFile() as output:
                try:
                    result = subprocess.run(
                        box + command,
                        stdin=subprocess.DEVNULL,
                        stdout=output,
                        stderr=subprocess.STDOUT,
                        timeout=95,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise PaperError("编译超时，请检查宏定义或缩小项目。") from exc
                output.seek(0)
                data = output.read(1_000_000)
                if len(data) == 1_000_000:
                    output.seek(-8192, 2)
                    data += b"\n...\n" + output.read()
                text = data.decode("utf-8", "replace")
                with log.open("a", encoding="utf-8") as f:
                    f.write("\n=== " + " ".join(command) + " ===\n" + text)
            if result.returncode:
                if not required:
                    if doc:
                        doc.warn(f"{command[0]} 未能生成文献列表，请检查编译日志。")
                    return text
                if "bwrap:" in text:
                    raise PaperError(
                        "本机无法创建 Bubblewrap 隔离环境，已保留源码。请查看编译日志。"
                    )
                missing = re.search(r"File .([-\w.]+\.(?:cls|sty|tex)). not found", text)
                if missing:
                    raise PaperError(f"编译缺少 {missing[1]}，请补充宏包或上传完整项目。")
                message = next(
                    (
                        line
                        for line in text.splitlines()
                        if re.search(r"^! |:\d+: |^.*:fatal:", line)
                    ),
                    "",
                )
                raise PaperError(f"{command[0]} 编译失败。{message[:160] or '请查看编译日志。'}")
            return text

        log.write_text("", encoding="utf-8")
        xetex = [
            "xelatex",
            "-no-shell-escape",
            "-no-parse-first-line",
            "-halt-on-error",
            "-file-line-error",
            "-interaction=nonstopmode",
            "-no-pdf",
            entry.name,
        ]
        if synctex:
            xetex.insert(-1, "-synctex=1")
        aux = entry.with_suffix(".aux")
        run(xetex)
        first = _small_file(aux)
        bbl = entry.with_suffix(".bbl")
        if not bbl.exists():
            if entry.with_suffix(".bcf").exists():
                run(["biber", entry.stem], required=False)
            elif r"\bibdata{" in first and r"\bibstyle{" in first:
                run(["bibtex", entry.stem], required=False)
        last = run(xetex)
        if (
            "Rerun to get" in last
            or "undefined references" in last
            or "undefined citations" in last
            or "Label(s) may have changed" in last
        ):
            last = run(xetex)
        run(["xdvipdfmx", "-o", "paperflow-out.pdf", entry.with_suffix(".xdv").name])
        result = entry.parent / "paperflow-out.pdf"
        if not result.is_file() or result.is_symlink() or result.stat().st_size < 100:
            raise PaperError("编译器没有生成有效的 PDF 文件。")
        if doc:
            if "undefined references" in last or "undefined citations" in last:
                doc.warn("编译后仍有未解析的引用，请在原模板 PDF 中核对。")
            if "Missing character:" in last:
                doc.warn("字体缺少部分字符，详见编译日志。")
            if doc.mode == "latex":
                update_refs(doc, _aux_files(aux, work))
        shutil.copyfile(result, dest)
        if synctex:
            sync_file = entry.with_suffix(".synctex.gz")
            if (
                sync_file.is_file()
                and not sync_file.is_symlink()
                and sync_file.stat().st_size < 24 * 1024**2
            ):
                shutil.copyfile(sync_file, synctex)
