import json
import re

import pymupdf as fitz
import pytest

from paperflow.core import Block, Document, PaperError, Token
from paperflow.export import markdown, reader_html, safe_math, tex_reflow
from paperflow.pipeline import edit
from paperflow.reflow import (
    Glyph,
    fit_illustration,
    open_pdf,
    paragraph,
    reading_order,
    reference_entries,
    select_pages,
)
from paperflow.translation import structural_prefix
from paperflow.vision import Rect, Region, clean_prediction


def test_pages():
    assert select_pages(" 1-4, 2， 7,5–6 ", 10) == list(range(1, 8))
    assert select_pages("", 2) == [1, 2]
    for s in ["0", "-1", "2-1", "5", ",", "1,", "1:3", "1,one"]:
        with pytest.raises(PaperError):
            select_pages(s, 4)
    with pytest.raises(PaperError):
        select_pages("", 151)
    assert select_pages("14", 151) == [14]


def test_invalid_pdf_and_password(tmp_path):
    path = tmp_path / "paper.pdf"
    path.write_text("wrong type")
    with pytest.raises(PaperError):
        open_pdf(path)
    with fitz.open() as doc:
        doc.new_page()
        doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="reader", owner_pw="owner")
    with pytest.raises(PaperError, match="加密"):
        open_pdf(path)


def test_multicolumn_reading_order():
    def region(k, x, y, w, h):
        return Region(k, Rect(x, y, x + w, y + h), 1)

    boxes = [
        region("title", 30, 20, 530, 38),
        region("a", 35, 75, 240, 70),
        region("b", 35, 155, 235, 76),
        region("c", 320, 70, 236, 140),
        region("figure", 40, 245, 510, 120),
        region("d", 40, 403, 240, 85),
        region("e", 320, 395, 240, 90),
    ]
    assert [r.kind for r in reading_order(list(reversed(boxes)), 600)] == [
        "title",
        "a",
        "b",
        "c",
        "figure",
        "d",
        "e",
    ]
    assert reading_order([], 600) == []


def test_illustration_reaches_all_of_an_embedded_label():
    box = Region("figure", Rect(157, 68, 469, 250), 0.9)
    clipped = Glyph(Rect(147, 71, 156, 78), "S", group=8)
    visible = Glyph(Rect(159, 71, 166, 78), "c", group=8)
    other = Glyph(Rect(141, 71, 146, 78), "Z", group=11)
    result = fit_illustration(box, [clipped, visible, other], [box], Rect(0, 0, 612, 800))
    assert result.x0 == 147


def test_column_join_and_markers():
    formula = Token("math", "x_i", "x_i", score=0.9)
    text, tokens = paragraph(
        [
            Glyph(Rect(0, 0, 50, 10), "A result [2, 5] de-"),
            Glyph(Rect(0, 14, 80, 24), "pends on"),
            Glyph(Rect(81, 14, 91, 24), "", token=formula),
            Glyph(Rect(92, 14, 140, 24), "and data."),
        ]
    )
    assert text == "A result ⟦0⟧ depends on ⟦1⟧ and data."
    assert tokens[1] == formula and tokens[0].text == "2, 5"


@pytest.mark.parametrize(
    "value,label,rest",
    [
        ("3 Model Architecture", "3 ", "Model Architecture"),
        ("6.1 Results", "6.1 ", "Results"),
        ("Figure 2: An example.", "图 2：", "An example."),
        ("Table 10. Top scores.", "表 10：", "Top scores."),
    ],
)
def test_caption_numbers(value, label, rest):
    b = Block("heading" if value[0].isdigit() else "caption", value)
    assert structural_prefix(b) == (label, rest)


def test_footnote_markers_stay_out_of_translation():
    for number in ("5", "∗", "†", "‡"):
        b = Block("footnote", number + " We measured 3.7 units.", page=9)
        assert structural_prefix(b) == (number + " ", "We measured 3.7 units.")
    b = Block("footnote", "5 times faster.", file="text.tex")
    assert structural_prefix(b) == ("", b.source)


def test_numbered_bibliography_keeps_indentation_and_links():
    glyphs = [
        Glyph(Rect(35, 25, 160, 36), "[10] Example author."),
        Glyph(Rect(48, 37, 172, 48), "Paper one. 2026."),
        Glyph(Rect(35, 53, 180, 64), "[11] Another author. Paper two."),
    ]
    refs = reference_entries(glyphs, 7, Rect(0, 0, 200, 200))
    assert len(refs) == 2 and all(b.kind == "references" and not b.translate for b in refs)
    assert refs[0].source == "⟦0⟧ Example author. Paper one. 2026."
    assert refs[0].bbox[3] < refs[1].bbox[1]
    assert all(b.tokens[0].kind == "bibitem" for b in refs)
    d = Document(
        "pdf",
        "paper",
        [
            Block("paragraph", "See ⟦0⟧.", tokens=[Token("cite", "[10, 11, 13]", "10, 11, 13")]),
            *refs,
        ],
        metadata={"bibliography_index": {"10": 1, "11": 2}},
    )
    tex = tex_reflow(d)
    assert r"\hyperlink{pfref-1}{10}, \hyperlink{pfref-2}{11}, 13" in tex
    assert r"\hypertarget{pfref-2}{[11]}" in tex
    assert d.stats()["references"] == 1 and "[10] Example author." in markdown(d)


@pytest.mark.parametrize(
    "text",
    [
        r"\frac{Q K^T}{\sqrt{d_k}}",
        r"\begin{aligned}a&=b\\c&=d\end{aligned}",
        r"\sum_{i=1}^n \alpha_i",
        r"\text{cost is }25\%",
        r"\left\{ x : x\in\mathbb{R}\right\}",
    ],
)
def test_safe_math(text):
    assert safe_math(text)


@pytest.mark.parametrize(
    "text",
    [
        r"\input{local}",
        r"\href{https://x.y}{click}",
        r"\begin{document}text\end{document}",
        "$a$",
        r"\frac{a}{",
        r"\def\r{e}",
        r"^^5cinput{demo}",
        r"\begin{aligned}x\end{matrix}",
        r"\begin{matrix}",
        r"\end{cases}",
        "",
        "x" * 4001,
    ],
)
def test_unusable_math(text):
    assert not safe_math(text)


def test_formula_cleanup():
    assert clean_prediction(r"$$ \mathrm { V a r } ( x _ { 1 } ) $$") == r"\mathrm{Var}( x_1 )"
    assert clean_prediction(r"0 . 0 6 2 5") == "0.0625"
    assert clean_prediction(r"\alpha x + \beta y") == r"\alpha x + \beta y"


def test_edit_and_export():
    d = Document(
        "pdf",
        "paper.pdf",
        [
            Block(
                "paragraph",
                "We test ⟦0⟧.",
                tokens=[Token("math", "x_0", "x_0", image="i.png", score=0.7)],
            ),
            Block("formula", "x_1", translate=False, image="m.png", score=0.9, number="(2)"),
        ],
    )
    with pytest.raises(PaperError, match="保留"):
        edit(d, [{"index": 0, "text": "丢失公式"}])
    for change in [
        {"index": 0, "token": 9, "text": "a"},
        {"index": 1, "text": r"\input{file}"},
        {"index": 2, "text": "abc"},
    ]:
        with pytest.raises(PaperError):
            edit(d, [change])
    edit(
        d,
        [
            {"index": 0, "text": "试验 ⟦0⟧。"},
            {"index": 0, "token": 0, "text": "z_0"},
            {"index": 1, "text": "z_1"},
        ],
    )
    assert d.blocks[0].tokens[0].raw == "x_0"
    assert d.blocks[1].source == "x_1"
    assert d.blocks[0].tokens[0].text == "z_0" and d.blocks[1].target == "z_1"
    assert "z_0" in tex_reflow(d) and "z_1" in tex_reflow(d)
    assert r"\tag*{(2)}" in tex_reflow(d)
    assert "assets/m.png" in tex_reflow(d, use_images=True)
    assert "试验 $z_0$。" in markdown(d)
    assert "We test $x_0$." in markdown(d, False)
    d.mode = "latex"
    with pytest.raises(PaperError, match="锁定"):
        edit(d, [{"index": 1, "text": "x_2"}])


def test_offline_html_is_data_not_code(tmp_path):
    bad = "</script><script>window.bad=true</script>"
    d = Document("latex", bad, [Block("title", bad)])
    dest = tmp_path / "doc.html"
    reader_html(d, tmp_path, dest)
    out = dest.read_text()
    assert bad not in out
    payload = re.search(r'<script id="data" type="application/json">(.*?)</script>', out)
    assert json.loads(payload[1])["blocks"][0]["source"] == bad
    assert "data:font/woff2" in out and 'src="https://' not in out


def test_split_column_and_page_continuation():
    from paperflow.reflow import join_continuations

    a = Block(
        "paragraph",
        "This is ⟦0⟧ long-",
        tokens=[Token("math", "x", "x")],
        page=1,
        bbox=[0.1, 0.65, 0.45, 0.87],
    )
    b = Block(
        "paragraph",
        "distance ⟦0⟧ text.",
        tokens=[Token("math", "y", "y")],
        page=1,
        bbox=[0.54, 0.14, 0.9, 0.27],
    )
    c = Block("paragraph", "An unrelated sentence.", page=2, bbox=[0.1, 0.1, 0.4, 0.2])
    result = join_continuations([a, b, c])
    assert result == [a, c]
    assert a.source == "This is ⟦0⟧ long-distance ⟦1⟧ text."
    assert [t.raw for t in a.tokens] == ["x", "y"]
    assert a.continuations == [[1, 0.54, 0.14, 0.9, 0.27]]


def test_extension_font_does_not_leak_parentheses():
    from paperflow.reflow import assign

    p = Region("paragraph", Rect(5, 50, 130, 70), 1)
    eq = Region("formula", Rect(36, 71, 119, 90), 1)
    g = Glyph(Rect(51, 64, 60, 73), "(", "CMEX10")
    groups = assign([g], [p, eq], Rect(0, 0, 200, 300))
    assert groups[id(eq)] == [g]
    assert not groups[id(p)]
