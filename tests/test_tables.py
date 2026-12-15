"""Table extraction, display sizing and template compatibility."""

import pymupdf as fitz
import pytest
from PIL import Image

from paperflow.audit import compare
from paperflow.compiler import update_refs
from paperflow.core import Block, Document
from paperflow.export import markdown, reader_html, tex_reflow
from paperflow.latex import compatible_template, image_width, parse_project, write_project
from paperflow.reflow import pdf_grid
from paperflow.sync import table_bounds
from paperflow.tables import parse_table, table_html


def test_wrapped_multifile_table_and_inline_math(tmp_path):
    folder = tmp_path / "source"
    folder.mkdir()
    (folder / "main.tex").write_text(r"""\documentclass{article}
\newcommand{\ours}{My Model\xspace}
\newcommand{\papertitle}{\ours: A test paper}
\title{\papertitle}
\begin{document}
\begin{table}
\caption{Example results}
\resizebox{\textwidth}{!}{%
\begin{tabular}{@{}l*{2}{r}@{}}
\toprule
\multirow{2}{*}{Item} & \multicolumn{2}{c}{Accuracy (\%)} \\
\cmidrule(lr){2-3}
 & A & B \\[2pt]
\midrule
\input{rows}
\end{tabular}}
\end{table}
\end{document}""")
    (folder / "rows.tex").write_text(r"""A \& B~\citep{c} & \cmark & $x_1^2$\\
% unused & ignored & cells\\
\rowcolor{blue!9}\ours & \xmark & \textbf{89.7}\,$\pm$\,0.5\\
\bottomrule""")
    doc = parse_project(folder, "demo", tmp_path / "assets")
    assert [b.kind for b in doc.blocks] == ["title", "caption", "table"]
    assert doc.blocks[0].tokens[0].text == "My Model"
    b = doc.blocks[2]
    assert not b.translate and r"\input{rows}" in b.source
    grid = b.table
    assert grid["head"] == 2 and grid["columns"] == 3 and not grid["uncertain"]
    rows = grid["rows"]
    assert len(rows) == 4
    assert rows[0]["cells"][0]["rowspan"] == 2
    assert rows[0]["cells"][1]["colspan"] == 2
    assert len(rows[1]["cells"]) == 2
    assert rows[1]["cells"][0]["align"] == "right"
    assert rows[2]["cells"][2]["parts"] == [{"type": "math", "value": "x_1^2"}]
    assert rows[3]["tint"]
    assert rows[3]["cells"][2]["parts"][0]["style"] == "bold"
    update_refs(doc, r"\bibcite{c}{{15}{2025}}")
    rendered = markdown(doc)
    for value in (
        "<table>",
        'rowspan="2"',
        'colspan="2"',
        "A &amp; B [15]",
        "Accuracy (%)",
        "✓",
        "✗",
        "$x_1^2$",
        "My Model",
        "<strong>89.7</strong>",
        r"$\pm$",
    ):
        assert value in rendered
    assert r"\input" not in rendered
    doc.save(tmp_path / "doc.json")
    assert Document.load(tmp_path / "doc.json").blocks[2].table == grid
    reader_html(doc, tmp_path / "assets", tmp_path / "reader.html")
    assert '"columns": 3' in (tmp_path / "reader.html").read_text()


@pytest.mark.parametrize(
    ("begin", "end"),
    [
        (r"\begin{tabular*}{\linewidth}[t]{lc}", "tabular*"),
        (r"\begin{tabularx}{\textwidth}{lX}", "tabularx"),
        (r"\begin{longtable}[c]{c|c}", "longtable"),
        (r"\begin{tabular}{>{\centering}p{2cm}r}", "tabular"),
        (r"\begin{tblr}{colspec={lc},hlines}", "tblr"),
    ],
)
def test_common_tables(begin, end):
    grid = parse_table(
        begin + r"\hline A & B\\\hline\makecell{Line 1\\Line 2} & \(a+b\)\\\hline\end{" + end + "}"
    )
    assert grid["columns"] == 2 and len(grid["rows"]) == 2
    assert grid["rows"][1]["cells"][0]["parts"][0]["value"] == "Line 1\nLine 2"
    assert grid["rows"][1]["cells"][1]["parts"] == [{"type": "math", "value": "a+b"}]


def test_complex_macros_fallback_and_safe_table_text(tmp_path):
    raw = r"\begin{tabular}{lc}\unknown{<script>alert(1)</script>}& 5\\\end{tabular}"
    grid = parse_table(raw)
    assert grid["uncertain"]
    assert "<script>" not in table_html(grid)
    assert "&lt;script&gt;" in table_html(grid)
    b = Block("table", source=raw, table=grid, image="table.png", translate=False)
    assert markdown(Document("latex", "main.tex", [b])).startswith("![表](assets/")
    bad = r"\begin{tabular}{cl}\input{../outside}\end{tabular}"
    assert parse_table(bad) is None
    assert parse_table(bad, read=lambda name: r"\input{../outside}") is None
    (tmp_path / "outside.tex").write_text("PRIVATE")
    folder = tmp_path / "paper"
    folder.mkdir()
    (folder / "main.tex").write_text(
        "\\documentclass{article}\\begin{document}" + bad + "\\end{document}"
    )
    assert parse_project(folder, "paper", None).blocks[0].table is None
    assert parse_table(r"\begin{tabular}{c}\multicolumn{9999999}{c}{x}\end{tabular}") is None


def test_authored_sizes_skip_preloaded_resources_and_preserve_template(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    for fname in ("logo", "chart"):
        Image.new("RGB", (600, 300), "blue").save(root / (fname + ".png"))
    tex = r"""\documentclass{article}
\begin{document}
{\setbox0\hbox{\includegraphics{logo.png}}}
\begin{figure}
\begin{subfigure}{.46\textwidth}\includegraphics[width=\linewidth]{chart}\end{subfigure}
\includegraphics[height=15.2mm]{chart}
\end{figure}
\vskip 3mm
Regular text.
\end{document}"""
    template = b"\\pdfoutput=1\n\\DisableLigatures{encoding = *}\n% keep \xe9\n"
    (root / "main.tex").write_text(tex)
    (root / "custom.cls").write_bytes(template)
    doc = parse_project(root, "example", tmp_path / "assets")
    images = [b for b in doc.blocks if b.kind == "figure"]
    assert [b.display_width for b in images] == [0.46, 0.2]
    assert [b.image for b in images] == ["fig-1.png", "fig-1.png"]
    assert len(list((tmp_path / "assets").iterdir())) == 1
    assert all("3mm" not in b.source for b in doc.blocks)
    assert image_width(r"\includegraphics[width=.72\columnwidth]{data}") == 0.72
    assert image_width(r"\includegraphics[width=1.3\linewidth]{x}") == 1
    assert image_width(r"\includegraphics[width=3cm,height=1cm]{x}", 2) == pytest.approx(
        2 / 15.2, abs=0.0001
    )
    target = tmp_path / "project"
    write_project(doc, root, target)
    assert (root / "custom.cls").read_bytes() == template
    adapted = (target / "custom.cls").read_bytes()
    assert adapted == compatible_template(template) == compatible_template(adapted)
    assert b"\\ifdefined" in adapted and b"keep \xe9" in adapted
    assert (target / "main.tex").read_text().count(r"\vskip 3mm") == 1
    totals, diff = compare(root, target)
    assert not diff and totals["兼容适配模板"] == 1
    (target / "custom.cls").write_bytes(adapted + b"% unexpected\n")
    assert compare(root, target)[1]


def test_pdf_table_native_grid_real_page():
    with fitz.open() as pdf:
        page = pdf.new_page(width=360, height=320)
        for y in (70, 110, 150, 190):
            page.draw_line((40, y), (300, y), width=0.5)
        for x in (40, 170, 300):
            page.draw_line((x, 70), (x, 190), width=0.5)
        for i, (left, right) in enumerate([("Name", "Score"), ("A", "94.3"), ("B", "95.7")]):
            page.insert_text((52, 95 + 40 * i), left)
            page.insert_text((184, 95 + 40 * i), right)
        box = fitz.Rect(38, 48, 335, 216)
        exact = table_bounds(page, box, r"\toprule\bottomrule")
        assert exact == fitz.Rect(40, 70, 300, 190)
        grid = pdf_grid(page, exact + (-1, -1, 1, 1))
        assert grid and grid["uncertain"] and grid["columns"] == 2
        assert grid["rows"][-1]["cells"][-1]["parts"][0]["value"] == "95.7"
        assert not pdf_grid(page, fitz.Rect(0, 230, 220, 300))
    doc = Document(
        "pdf",
        "native",
        [
            Block("table", image="p1.png", display_width=0.8),
            Block("figure", image="p2.png", display_width=0.46),
        ],
    )
    tex = tex_reflow(doc)
    assert r"width=0.800\linewidth,max height=.72\textheight" in tex
    assert r"width=0.460\linewidth,max height=.57\textheight" in tex
