"""One pipeline shared by the CLI and the loopback web application."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from . import providers
from .compiler import compile_tex
from .core import MAX_UPLOAD, Block, Document, PaperError, Progress, silent, valid_markers
from .export import human, safe_math, tex_reflow, write_auxiliary, zip_folder
from .inputs import fetch_arxiv, unpack
from .latex import parse_project, write_project
from .paired import paired_pdf
from .reflow import open_pdf, parse_pdf
from .sync import index_locations
from .translation import (
    default_engine,
    engines,
    read_glossary,
    refresh_translation_warnings,
    translate,
)
from .vision import pdf_image, recognizer

EXPORTS = (
    "translated.pdf",
    "original.pdf",
    "bilingual.pdf",
    "formula.png",
    "project.zip",
    "reader.html",
    "markdown.zip",
    "paper.tex",
    "paper.md",
    "document.json",
    "compile.log",
    "original.log",
)
IMAGES = {".png", ".jpeg", ".jpg", ".webp"}


@dataclass
class Options:
    filename: str
    arxiv: str = ""
    engine: str = "auto"
    mode: str = "auto"
    pages: str = ""
    main: str = ""
    glossary: str = ""
    ocr: bool = False
    compile: bool = True
    changes: list[dict] = field(default_factory=list)
    api_model: str = ""
    api_id: str = ""

    def check(self) -> None:
        if self.mode not in ("auto", "latex", "pdf", "formula"):
            raise PaperError("无法识别处理模式。")
        if self.mode == "formula" or Path(self.filename).suffix.lower() in IMAGES:
            self.engine = "none"
        if self.engine == "auto":
            self.engine = default_engine()
        if self.engine != "api":
            self.api_model = self.api_id = ""
        elif not self.changes:
            service = providers.current().select(self.api_model, self.api_id)
            self.api_model, self.api_id = service.model, service.identity
        if not self.changes and not engines().get(self.engine):
            raise PaperError("所选翻译引擎未安装或未配置。")
        read_glossary(self.glossary)


def from_formula(src: Path, name: str, assets: Path) -> Document:
    try:
        with Image.open(src) as orig:
            if orig.width * orig.height > 20_000_000 or min(orig.size) < 5:
                raise PaperError("请上传像素数不超过 2000 万的完整公式图片。")
            im = ImageOps.exif_transpose(orig).convert("RGBA")
            white = Image.new("RGB", im.size, "white")
            white.paste(im, mask=im.getchannel("A"))
            white.thumbnail((3000, 1800))
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise PaperError("无法解码公式图片，请使用 PNG、JPEG 或 WebP。") from exc
    if white.convert("L").resize((1, 1)).getpixel((0, 0)) < 100:
        white = ImageOps.invert(white)
    white.save(assets / "formula.png")
    latex, score = recognizer().read(white, limit=512)
    if not safe_math(latex):
        score = 0
    doc = Document(
        "formula",
        name,
        [Block("formula", latex, image="formula.png", score=score, translate=False)],
        translated=False,
        engine="none",
    )
    if not latex:
        doc.warn("未能识别出公式，请裁去多余内容或手动输入 LaTeX。")
    return doc


def parse(work: Path, src: Path, options: Options, progress: Progress) -> Document:
    name = options.filename
    if options.arxiv and not src.exists():
        progress(2, "从 arXiv 获取论文")
        fetch_arxiv(options.arxiv, src, pdf=options.mode == "pdf")
    if not src.is_dir() and (not src.is_file() or src.stat().st_size > MAX_UPLOAD):
        raise PaperError("没有可用的输入，或文件大于 100 MB。")
    assets = work / "assets"
    assets.mkdir(exist_ok=True)
    if options.mode == "formula" or Path(name).suffix.lower() in IMAGES:
        progress(16, "识别公式结构与符号")
        return from_formula(src, name, assets)
    is_pdf = False
    if src.is_file():
        with src.open("rb") as f:
            is_pdf = f.read(900).lstrip().startswith(b"%PDF-")
    if is_pdf or options.mode == "pdf" or name.lower().endswith(".pdf"):
        progress(3, "检查 PDF 文字层")
        if not (work / "input.pdf").exists():
            shutil.copyfile(src, work / "input.pdf")
        doc = parse_pdf(work / "input.pdf", name, assets, options.pages, options.ocr, progress)
        if options.arxiv and options.mode != "pdf":
            doc.warn("arXiv 仅提供了 PDF，已改用版面识别和重排。")
        return doc
    progress(4, "检查项目结构与主文件")
    source = work / "source"
    if not source.exists():
        with tempfile.TemporaryDirectory(dir=work) as temp:
            unpack(src, name, Path(temp) / "source")
            (Path(temp) / "source").rename(source)
    progress(7, "提取正文，保护公式和引用")
    return parse_project(source, name, assets, options.main)


def edit(doc: Document, changes: list[dict]) -> None:
    if not changes or len(changes) > 500:
        raise PaperError("请选择要修改的段落或公式。")
    for change in changes:
        index, text, key = change["index"], change["text"].strip(), change.get("token")
        if not 0 <= index < len(doc.blocks) or not text or len(text) > 20_000 or "\0" in text:
            raise PaperError("请检查段落编号和内容。")
        b = doc.blocks[index]
        if b.kind == "formula" or key is not None:
            if doc.mode == "latex":
                raise PaperError("源文件中的公式已锁定，可下载 LaTeX 工程修改。")
            if not safe_math(text):
                raise PaperError("请只输入公式主体，检查括号及支持的数学命令，勿添加美元符号。")
            if key is not None:
                if not 0 <= key < len(b.tokens) or b.tokens[key].kind != "math":
                    raise PaperError("找不到指定的行内公式。")
                b.tokens[key].text, b.tokens[key].score = text, 1.0
            else:
                b.target, b.score = text, 1.0
        else:
            if not b.translate or not valid_markers(b.source, text):
                raise PaperError("请按原顺序保留全部 ⟦数字⟧ 标记，避免丢失公式或引用。")
            b.target = text
            if doc.mode == "latex":
                doc.translated = True
            b.note = ""
        b.edited = True
    if doc.mode != "formula":
        refresh_translation_warnings(doc)
    if doc.mode == "formula" and doc.blocks[0].target:
        doc.warnings = [s for s in doc.warnings if "未能识别出公式" not in s]


def _pdf_pages(path: Path) -> int:
    if not path.is_file():
        return 0
    with open_pdf(path) as pdf:
        return pdf.page_count


def _project(doc: Document, work: Path, project: Path):
    if doc.mode == "latex":
        return write_project(doc, work / "source", project)
    if not project.exists():
        shutil.copytree(work / "assets", project / "assets")
    doc.main = "main.tex"
    lines = []
    (project / doc.main).write_text(tex_reflow(doc, line_map=lines), encoding="utf-8")
    return lines


def _fallback_math(
    doc: Document, message: str, lines: list[tuple[int, int]], force_all=False
) -> bool:
    """Keep the user's project compilable and use crops only for broken math blocks."""
    error = re.search(r"main\.tex:(\d+):", message)
    row = int(error[1]) if error else None
    changed = False
    for b, (start, end) in zip(doc.blocks, lines, strict=True):
        if not force_all and row and not start <= row <= end + 1:
            continue
        if b.kind == "formula" and b.image and b.score:
            b.score = 0.0
            changed = True
        for t in b.tokens:
            if t.kind == "math" and t.image and t.score:
                t.score = 0.0
                changed = True
    return changed


def _math_warnings(doc: Document) -> None:
    if doc.mode == "latex":
        return
    doc.warnings = [
        s
        for s in doc.warnings
        if "处公式识别把握较低" not in s and "处公式在排版中使用原图" not in s
    ]
    scores = [(b.score or 0) for b in doc.blocks if b.kind == "formula"]
    scores.extend((t.score or 0) for b in doc.blocks for t in b.tokens if t.kind == "math")
    doubtful = sum(0 < s < 0.80 for s in scores)
    if doubtful:
        doc.warn(f"有 {doubtful} 处公式识别把握较低，请对照保留的原图校正。")
    if missing := scores.count(0):
        doc.warn(f"有 {missing} 处公式在排版中使用原图，识别文本可在阅读器中核对和修正。")


def export(
    doc: Document, work: Path, out: Path, options: Options, progress: Progress = silent
) -> dict:
    """Stage all artifacts before publication. A failed correction keeps the previous PDF."""
    out.mkdir(parents=True, exist_ok=True)
    # The system temp directory and the user's export directory may be on
    # different mounts. Stage next to the final files for atomic replacement.
    with tempfile.TemporaryDirectory(dir=out, prefix=".publish-") as temp:
        staging = Path(temp)
        project = staging / "project"
        progress(86, "校验结构并生成可编辑源码")
        lines = _project(doc, work, project)
        src_sync = staging / "src.synctex.gz"
        target_sync = staging / "translated.synctex.gz"
        if doc.mode == "pdf":
            shutil.copyfile(work / "input.pdf", staging / "original.pdf")
        elif doc.mode == "latex" and options.compile:
            if (out / "original.pdf").exists():
                shutil.copyfile(out / "original.pdf", staging / "original.pdf")
                if (out / "original.log").is_file():
                    shutil.copyfile(out / "original.log", staging / "original.log")
            else:
                progress(88, "编译原文以备对照")
                try:
                    compile_tex(
                        work / "source",
                        doc.main,
                        staging / "original.pdf",
                        staging / "original.log",
                        doc if not doc.translated else None,
                        synctex=src_sync,
                    )
                except PaperError as exc:
                    doc.warn("原文 PDF 未生成。" + str(exc))
        translated = staging / "translated.pdf"
        if options.compile:
            progress(91, "使用 XeLaTeX 排版，解析交叉引用")
            if doc.mode == "latex" and not doc.translated and (staging / "original.pdf").exists():
                shutil.copyfile(staging / "original.pdf", translated)
            else:
                for attempt in range(4):
                    try:
                        compile_tex(
                            project,
                            doc.main,
                            translated,
                            staging / "compile.log",
                            doc,
                            synctex=target_sync if doc.mode != "formula" else None,
                        )
                        break
                    except PaperError as exc:
                        reason = str(exc)
                        if (
                            doc.mode != "latex"
                            and "xelatex 编译失败" in reason
                            and not options.changes
                            and attempt < 3
                            and _fallback_math(doc, reason, lines, force_all=attempt == 2)
                        ):
                            progress(92 + attempt, "为无法排版的公式保留原图")
                            lines = _project(doc, work, project)
                            continue
                        if options.changes and (out / "translated.pdf").is_file():
                            raise PaperError(
                                "本次修改未通过编译，已保留上个版本。" + reason
                            ) from exc
                        doc.warn("PDF 未生成。" + reason)
                        break
        _math_warnings(doc)
        doc.metadata["output_pages"] = _pdf_pages(translated)
        if doc.mode == "formula" and translated.exists():
            with open_pdf(translated) as pdf:
                pdf_image(pdf[0], max_side=3200, scale=8).save(staging / "formula.png")
        elif doc.mode == "pdf":
            index_locations(doc, translated, target_sync, work / "assets", True, lines)
        if doc.mode == "latex":
            doc.pages = _pdf_pages(staging / "original.pdf")
            progress(95, "关联原文和译文位置，提取表格预览")
            if "original" not in doc.metadata.get("locations", {}):
                index_locations(doc, staging / "original.pdf", src_sync, work / "assets", False)
            if doc.translated:
                index_locations(doc, translated, target_sync, work / "assets", True, lines)
            elif "original" in doc.metadata.get("locations", {}):
                doc.metadata["locations"]["translated"] = doc.metadata["locations"]["original"]
        if (
            translated.is_file()
            and (staging / "original.pdf").is_file()
            and (doc.mode == "pdf" or doc.translated)
        ):
            progress(96, "对齐两侧页码，生成对照 PDF")
            try:
                paired_pdf(doc, staging / "original.pdf", translated, staging / "paired.tmp")
                if (staging / "paired.tmp").is_file():
                    (staging / "paired.tmp").replace(staging / "bilingual.pdf")
            except (RuntimeError, ValueError, OSError, IndexError):
                doc.warn("双页对照文件未生成，仍可单独查看原文和排版 PDF。")
        progress(97, "打包源码、双语阅读页与 Markdown")
        zip_folder(project, staging / "project.zip")
        shutil.copyfile(project / doc.main, staging / "paper.tex")
        write_auxiliary(doc, work / "assets", staging)
        progress(99, "保存阅读结果")
        published = [f for f in EXPORTS if (staging / f).exists()]
        for file in published:
            os.replace(staging / file, out / file)
        return {
            "mode": doc.mode,
            "files": published,
            "stats": doc.stats(),
            "main": doc.main,
            "warnings": doc.warnings,
            "output_pages": doc.metadata.get("output_pages", 0),
            "title": next(
                (
                    "".join(p if isinstance(p, str) else human(p) for p in b.split())[:160]
                    for b in doc.blocks
                    if b.kind == "title"
                ),
                doc.name,
            ),
        }


def run(src: Path, work: Path, out: Path, options: Options, progress: Progress = silent) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    options.check()
    checkpoint = work / "checkpoint.json"
    if options.changes:
        doc = Document.load(out / "document.json")
        edit(doc, options.changes)
    else:
        if checkpoint.exists():
            doc = Document.load(checkpoint)
        else:
            doc = parse(work, src, options, progress)
            doc.save(checkpoint)
        start = 56 if doc.mode == "pdf" else 10
        if doc.mode != "formula":
            progress(start, "准备翻译引擎" if options.engine != "none" else "整理原文")
            translate(
                doc,
                options.engine,
                read_glossary(options.glossary),
                progress,
                start=start,
                checkpoint=checkpoint,
                provider=providers.current().select(options.api_model, options.api_id)
                if options.engine == "api"
                else None,
            )
    result = export(doc, work, out, options, progress)
    progress(100, "处理完成")
    return result
