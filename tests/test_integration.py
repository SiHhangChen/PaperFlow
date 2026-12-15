"""Opt-in tests of real XeLaTeX, OCR and neural translation. No remote requests."""

import os
import shutil
import zipfile

import pymupdf as fitz
import pytest

from paperflow.core import ROOT, Block, Document, PaperError
from paperflow.pipeline import Options, export, run
from paperflow.reflow import parse_pdf

pytestmark = pytest.mark.skipif(
    os.getenv("PAPERFLOW_INTEGRATION") != "1", reason="requires local models and Bubblewrap"
)
EXAMPLES = ROOT / "examples"


def pdf_text(f):
    with fitz.open(f) as pdf:
        return "\n".join(p.get_text() for p in pdf)


def test_multifile_round_trip(tmp_path):
    work, out = tmp_path / "work", tmp_path / "out"
    src = EXAMPLES / "measurements.zip"
    env = Options(src.name, engine="local")
    r = run(src, work, out, env)
    assert r["mode"] == "latex" and r["stats"]["formulas"] == 16
    assert r["output_pages"] >= 1, r
    assert r["stats"]["translated"] >= 10
    assert not any("未解析的引用" in w for w in r["warnings"])
    d = Document.load(out / "document.json")
    assert len(d.metadata["locations"]["original"]) == len(d.blocks)
    assert len(d.metadata["locations"]["translated"]) >= 17
    assert [b.number for b in d.blocks if b.kind == "formula"] == ["(1)", "(2)", "(3)", "(4)"]
    md = (out / "paper.md").read_text()
    assert r"\tag{4}" in md and r"\operatorname{Var}" in md and r"\Var" not in md
    assert "Averaging Noisy Measurements" in pdf_text(out / "original.pdf")
    translated = pdf_text(out / "translated.pdf")
    assert "摘要" in translated
    assert "\\begin{equation}" in (work / "source/sections/results.tex").read_text()
    with zipfile.ZipFile(out / "project.zip") as z:
        assert {"variance.pdf", "main.tex", "sections/model.tex", "sections/results.tex"} <= set(
            z.namelist()
        )
        assert all(not f.endswith((".aux", ".xdv", ".log")) for f in z.namelist())
        assert b"\\eqref{eq:variance}" in z.read("sections/results.tex")
        assert b"\\usepackage{xeCJK}" in z.read("main.tex")
    title = "含噪测量值的平均"
    env.changes = [{"index": 0, "text": title}]
    run(src, work, out, env)
    assert title in pdf_text(out / "translated.pdf").replace(" ", "")
    assert "Averaging Noisy Measurements" in pdf_text(out / "original.pdf")
    assert title in (out / "reader.html").read_text()
    assert title in (out / "paper.md").read_text()


def test_pdftex_primitives_table_and_references(tmp_path):
    source = tmp_path / "demo.tex"
    tex = r"""\pdfoutput=1
\documentclass[pdftex,11pt]{article}
\pdfminorversion=7
\usepackage[pdftex]{graphicx}
\input{glyphtounicode}
\pdfgentounicode=1
\usepackage{amsmath,booktabs}
\renewcommand{\rmdefault}{ptm}
\renewcommand{\sfdefault}{phv}
\title{An example}
\begin{document}
\maketitle
\section{Introduction}
We use $x$ here. Refer to Equation~\eqref{eq:x} and \cite{source}.
\begin{equation}
  y=x^2 \label{eq:x}
\end{equation}
\begin{table}[ht]
\centering
\caption{Experimental results}
\begin{tabular}{lr}
\toprule
Method&Value\\
\midrule
\textsf{Baseline}&$13$\\
Result&$17$\\
\bottomrule
\end{tabular}
\end{table}
\begin{thebibliography}{9}
\bibitem{source} Example Author. An introductory paper. 2025.
\end{thebibliography}
\end{document}
"""
    source.write_text(tex)
    work, out = tmp_path / "work", tmp_path / "out"
    result = run(source, work, out, Options("demo.tex", engine="local"))
    assert "original.pdf" in result["files"] and "translated.pdf" in result["files"], result
    assert source.read_text() == tex and (work / "source/demo.tex").read_text() == tex
    d = Document.load(out / "document.json")
    assert d.metadata["adapted_pdftex"]
    assert next(t for b in d.blocks for t in b.tokens if t.kind == "ref").text == "1"
    assert "Example Author" in d.metadata["printed_references"]["1"]
    assert "[1] Example Author" in (out / "paper.md").read_text()
    table = next(b for b in d.blocks if b.kind == "table")
    assert table.image and (work / "assets" / table.image).stat().st_size > 1000
    assert "引言" in pdf_text(out / "translated.pdf")
    with fitz.open(out / "translated.pdf") as pdf:
        fonts = {f[3] for page in pdf for f in page.get_fonts()}
        assert any("TeXGyreTermes" in name for name in fonts)
        assert any("TeXGyreHeros" in name for name in fonts)


def test_pdf_and_scanned_page(tmp_path):
    src = EXAMPLES / "measurements.pdf"
    scan = tmp_path / "scan.pdf"
    with fitz.open(src) as original, fitz.open() as raster:
        p = original[0]
        pix = p.get_pixmap(matrix=fitz.Matrix(2.6, 2.6))
        raster.new_page(width=p.rect.width, height=p.rect.height).insert_image(p.rect, pixmap=pix)
        raster.save(scan, deflate=True)
    for kind, path in (("text", src), ("scan", scan)):
        d = parse_pdf(path, path.name, tmp_path / kind)
        assert d.metadata["ocr_pages"] == ([1] if kind == "scan" else [])
        assert d.stats()["figures"] == 1 and d.stats()["formulas"] >= 10
        equations = [b for b in d.blocks if b.kind == "formula"]
        assert [b.number for b in equations] == ["(1)", "(2)", "(3)", "(4)"]
        assert r"\sigma" in equations[2].source and r"\rho" in equations[2].source
        assert sum(len(b.continuations) for b in d.blocks) == 1
        assert all("gives ( )" not in b.source for b in d.blocks)
        assert any("0.0625" in b.source for b in d.blocks)
        assert all(0 <= a <= 1 for b in d.blocks for a in b.bbox)


def test_only_offending_formula_uses_crop_and_bad_edit_rolls_back(tmp_path):
    work, out = tmp_path / "work", tmp_path / "out"
    (work / "assets").mkdir(parents=True)
    shutil.copyfile(EXAMPLES / "equation.png", work / "assets/e.png")
    shutil.copyfile(EXAMPLES / "measurements.pdf", work / "input.pdf")
    d = Document(
        "pdf",
        "paper.pdf",
        [
            Block("formula", r"\frac", score=0.98, image="e.png", translate=False),
            Block("formula", r"\sqrt{2}", score=0.98, image="e.png", translate=False),
        ],
        pages=1,
        translated=False,
    )
    env = Options("paper.pdf", engine="none")
    result = export(d, work, out, env)
    assert result["output_pages"] == 1 and result["warnings"], result
    assert d.blocks[0].score == 0 and d.blocks[1].score > 0.9
    assert r"\sqrt{2}" in (out / "paper.tex").read_text()
    with zipfile.ZipFile(out / "project.zip") as z:
        assert z.read("main.tex") == (out / "paper.tex").read_bytes()
    prev = {name: (out / name).read_bytes() for name in result["files"]}
    env.changes = [{"index": 1, "text": r"\frac"}]
    with pytest.raises(PaperError, match="保留上个版本"):
        run(work / "upload", work, out, env)
    for name, value in prev.items():
        assert value == (out / name).read_bytes()


def test_screenshot_is_editable_and_typeset_tightly(tmp_path):
    src = EXAMPLES / "equation.png"
    out = tmp_path / "out"
    result = run(src, tmp_path / "work", out, Options(src.name))
    assert "formula.png" in result["files"]
    assert r"\rho" in (out / "paper.tex").read_text()
    with fitz.open(out / "translated.pdf") as pdf:
        assert pdf[0].rect.height < 100 and pdf[0].rect.width > pdf[0].rect.height


def test_pdf_reflow_outlines_and_bibliography(tmp_path):
    from paperflow.core import Token

    work, out = tmp_path / "work", tmp_path / "out"
    (work / "assets").mkdir(parents=True)
    shutil.copyfile(EXAMPLES / "measurements.pdf", work / "input.pdf")
    doc = Document(
        "pdf",
        "article.pdf",
        [
            Block("heading", "1 结果与分析", level=1),
            Block("paragraph", "相关研究见 ⟦0⟧。", tokens=[Token("cite", "[4]", "4")]),
            Block("heading", "1.1 附录", level=2),
            Block("heading", "参考文献", level=1),
            Block(
                "references",
                "⟦0⟧ Example Author. Title.",
                tokens=[Token("bibitem", "[4]", "4")],
                translate=False,
            ),
        ],
        pages=1,
        metadata={"bibliography_index": {"4": 4}},
    )
    result = export(doc, work, out, Options("article.pdf"))
    assert not result["warnings"]
    with fitz.open(out / "translated.pdf") as pdf:
        assert [r[:2] for r in pdf.get_toc()] == [
            [1, "1 结果与分析"],
            [2, "1.1 附录"],
            [1, "参考文献"],
        ]
        assert any(link.get("page") == 0 for link in pdf[0].get_links())
