import pymupdf as fitz
import pytest

from paperflow.core import Block, Document
from paperflow.paired import page_pairs, paired_pdf


@pytest.mark.parametrize("orig,tgt", [(1, 1), (1, 4), (7, 2), (2, 5), (4, 4), (15, 16), (19, 14)])
def test_never_omit_a_page(orig, tgt):
    d = Document("pdf", "paper", pages=orig)
    selected = list(range(3, 3 + orig))
    pairs = page_pairs(d, selected, tgt)
    assert [*dict.fromkeys(a for a, _ in pairs)] == selected
    assert [*dict.fromkeys(b for _, b in pairs)] == list(range(1, tgt + 1))
    assert len(pairs) == max(orig, tgt)
    assert pairs == sorted(pairs)


def test_use_body_anchors():
    d = Document(
        "pdf", "paper", [Block("paragraph", "paragraph", page=p) for p in (1, 1, 2, 3)], pages=3
    )
    d.metadata["locations"] = {"translated": {str(i): [i + 1] for i in range(4)}}
    assert page_pairs(d, [1, 2, 3], 4) == [(1, 1), (1, 2), (2, 3), (3, 4)]


def test_text_is_selectable_and_pages_are_limited(tmp_path):
    def generate(name, labels):
        p = tmp_path / name
        with fitz.open() as pdf:
            for text in labels:
                pdf.new_page().insert_text((20, 90), text)
            pdf.save(p)
        return p

    original = generate("original.pdf", ["first sheet", "second sheet", "third sheet"])
    target = generate("target.pdf", ["right half", "continued"])
    output = tmp_path / "paired.pdf"
    d = Document("pdf", "paper", [Block("heading", "Introduction", "引言", page=2)], pages=3)
    d.metadata = {"selected_pages": [2], "locations": {"translated": {"0": [1]}}}
    paired_pdf(d, original, target, output)
    with fitz.open(output) as paired:
        assert len(paired) == 2
        assert "引言" == paired.get_toc()[0][1]
        assert "second sheet" in paired[0].get_text() and "first sheet" not in paired[0].get_text()
        assert "right half" in paired[0].get_text() and "continued" in paired[1].get_text()
