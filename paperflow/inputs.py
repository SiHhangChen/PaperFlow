"""Import local documents and arXiv sources without executing archive contents."""

from __future__ import annotations

import gzip
import io
import re
import shutil
import stat
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

import httpx

from .core import MAX_UNPACKED, MAX_UPLOAD, PaperError

ARXIV = re.compile(r"(?:\d{4}\.\d{4,5}|[A-Za-z][A-Za-z.\-]+/\d{7})(?:v[1-9]\d*)?")
MAX_FILES = 4000
MAX_TEX = 8 * 1024**2
# Do not import executables, local configuration, generated .aux files or credentials.
PROJECT_TYPES = set(
    """
.tex .ltx .latex .sty .cls .clo .bib .bbl .bst .bbx .cbx .lbx .cfg .def .tikz .pgf
.png .jpeg .jpg .jpe .eps .ps .pdf .mps .svg .bmp .tif .tiff .pdf_tex .eps_tex
.dat .txt .csv .tsv .gnuplot .table .inc .texi .dtx .ist .gls .acronym .ind .glsdefs
.ttf .otf .tfm .pfb .map .enc .fd .ldf .mf .pro .code .list .alg .ipynb .py .c .cpp
.java .rs .m .r .jl .json .xml .md .lua .vrb .outlin .verbatim .mp .asy
""".split()
)


def arxiv_id(value: str) -> str:
    value = value.strip()
    if value.lower().startswith("arxiv:"):
        value = value[6:].strip()
    if value.startswith(("http://", "https://")):
        try:
            parsed = urlsplit(value)
        except ValueError as exc:
            raise PaperError("无法解析链接，请输入完整的 arXiv 地址或编号。") from exc
        if parsed.netloc.lower() not in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
            raise PaperError("仅接受 arxiv.org 的论文链接或 arXiv 编号。")
        value = re.sub(r"^/(abs|pdf|src|e-print|html)/", "", parsed.path).rstrip("/")
        value = value.removesuffix(".pdf")
    if not ARXIV.fullmatch(value):
        raise PaperError("无法解析 arXiv 编号，请输入类似 1706.03762 或完整论文链接。")
    return value


def fetch_arxiv(value: str, dest: Path, pdf: bool = False) -> str:
    ident = arxiv_id(value)
    url = f"https://arxiv.org/{'pdf' if pdf else 'src'}/{ident}"
    try:
        with httpx.stream(
            "GET",
            url,
            follow_redirects=True,
            timeout=75,
            headers={"User-Agent": "PaperFlow/0.1 (local academic reader)"},
        ) as res:
            if res.status_code in (404, 400):
                raise PaperError("arXiv 未提供该版本的文件，请核对编号，或改用上传 PDF。")
            if res.status_code == 429:
                raise PaperError("arXiv 当前限制访问，请稍后重试或直接上传已下载的文件。")
            res.raise_for_status()
            if "html" in res.headers.get("content-type", ""):
                raise PaperError("arXiv 未返回论文文件，请检查编号，或改用上传 PDF。")
            with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".download-") as tmp:
                part = Path(tmp) / "arxiv.part"
                with part.open("wb") as out:
                    for chunk in res.iter_bytes(65536):
                        if out.tell() + len(chunk) > MAX_UPLOAD:
                            raise PaperError("下载文件超过 100 MB。")
                        out.write(chunk)
                    if not out.tell():
                        raise PaperError("arXiv 返回了空文件，请稍后重试。")
                part.replace(dest)
    except httpx.HTTPError as exc:
        raise PaperError(
            f"无法从 arXiv 下载 {ident}，请检查网络，或手动上传源码包或 PDF。"
        ) from exc
    return ident


def safe_name(name: str) -> str:
    name = name.replace("\\", "/")
    path = PurePosixPath(name)
    if (
        path.is_absolute()
        or ".." in path.parts
        or ":" in name
        or len(name) > 500
        or any(ord(c) < 32 for c in name)
        or not path.name
    ):
        raise PaperError("压缩包包含不安全的文件路径。")
    return path.as_posix()


class Importer:
    def __init__(self, dest: Path):
        self.dest = dest
        self.dest.mkdir(parents=True, exist_ok=True)
        self.total = self.count = 0

    def add(self, name: str, size: int, stream) -> None:
        path = Path(safe_name(name))
        self.count += 1
        self.total += size
        if self.count > MAX_FILES or self.total > MAX_UNPACKED:
            raise PaperError("源码包过大，请控制在 4000 个文件及解压后 300 MB 以内。")
        if any(part.startswith(".") or part == "__MACOSX" for part in path.parts) or (
            path.suffix.lower() not in PROJECT_TYPES and path.suffix
        ):
            return
        out = self.dest / path
        if out.exists():
            raise PaperError(f"源码包包含重复的文件名 {path}。")
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("xb") as dst:
            shutil.copyfileobj(stream, dst, 65536)
        if out.stat().st_size != size:
            raise PaperError("解压后的文件大小异常。")

    def extract(self, src: Path, filename: str) -> None:
        if src.is_dir():
            if self.dest.resolve().is_relative_to(src.resolve()):
                raise PaperError("请将输出目录放在输入项目之外。")
            for path in sorted(src.rglob("*")):
                if path.is_symlink() or not path.is_file():
                    continue
                relative = path.relative_to(src)
                if any(p.startswith(".") for p in relative.parts):
                    continue
                with path.open("rb") as f:
                    self.add(str(relative), path.stat().st_size, f)
            return
        if src.stat().st_size > MAX_UPLOAD:
            raise PaperError("上传文件不能超过 100 MB。")
        with src.open("rb") as f:
            header = f.read(8)
        if header.startswith(b"%PDF-"):
            raise PaperError("该文件只有 PDF，请选择 PDF 识别与重排。")
        if zipfile.is_zipfile(src):
            with zipfile.ZipFile(src) as zf:
                for item in zf.infolist():
                    if item.is_dir():
                        continue
                    if stat.S_ISLNK(item.external_attr >> 16) or item.flag_bits & 1:
                        raise PaperError("请移除压缩包中的符号链接或加密文件。")
                    with zf.open(item) as f:
                        self.add(item.filename, item.file_size, f)
            return
        try:
            with tarfile.open(src, mode="r:*") as tf:
                for member in tf:
                    if member.isdir():
                        continue
                    if not member.isfile() or member.issparse():
                        raise PaperError("源码包中不能包含链接、设备或稀疏文件。")
                    with tf.extractfile(member) as f:
                        self.add(member.name, member.size, f)
            return
        except tarfile.ReadError:
            pass  # arXiv also returns gzip-compressed single-file documents.
        if header.startswith(b"\x1f\x8b"):
            with gzip.open(src, "rb") as f:
                data = f.read(MAX_TEX + 1)
        else:
            with src.open("rb") as f:
                data = f.read(MAX_TEX + 1)
        if len(data) > MAX_TEX or b"\x00" in data or b"\\documentclass" not in data:
            raise PaperError("未找到可用的 LaTeX 源码，请上传 .tex、.zip、.tar 或 .tar.gz 文件。")
        name = Path(filename).name
        if not re.fullmatch(r"[\w .-]+\.(?:tex|ltx|latex)", name, re.I):
            name = "main.tex"
        self.add(name, len(data), io.BytesIO(data))


def unpack(src: Path, filename: str, dest: Path) -> None:
    try:
        Importer(dest).extract(src, filename)
    except (tarfile.TarError, zipfile.BadZipFile, OSError, EOFError, ValueError) as exc:
        raise PaperError("文件损坏或格式不支持，请检查压缩包和文件名。") from exc


def read_tex(path: Path) -> str:
    if path.stat().st_size > MAX_TEX:
        raise PaperError(f"单个 TeX 文件超出 8 MB 限制，无法读取 {path.name}。")
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise PaperError(f"无法解码 {path.name}，请先转换为 UTF-8。")


def find_main(folder: Path, selected: str = "") -> str:
    if selected:
        path = folder / safe_name(selected)
        if path.is_file() and path.suffix.lower() in (".tex", ".latex", ".ltx"):
            return path.relative_to(folder).as_posix()
        raise PaperError("指定的 LaTeX 入口文件不存在。")
    candidates = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".tex", ".ltx", ".latex"):
            continue
        body = re.sub(r"(?<!\\)%[^\n]*", "", read_tex(path))
        if not re.search(r"\\documentclass\b", body):
            continue
        rank = (
            30 * bool(re.search(r"\\begin\s*\{document\}", body))
            + 15 * (path.stem.lower() == "main")
            + 6 * (path.stem.lower() in {"paper", "ms"})
            - 50 * bool(re.search(r"\\documentclass[^{}]*\{subfiles\}", body))
            - 10 * bool(re.search("sample|example|template|supplement", path.stem, re.I))
            + min(10, len(re.findall(r"\\(?:input|include|subfile)\b", body)))
            - len(path.relative_to(folder).parts)
        )
        candidates.append((-rank, -len(body), path.relative_to(folder).as_posix()))
    if not candidates:
        raise PaperError(r"没有找到带 \documentclass 的主文件。请提供完整的 LaTeX 项目。")
    return min(candidates)[2]
