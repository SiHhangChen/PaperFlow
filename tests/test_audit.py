import pytest

from paperflow.__main__ import main
from paperflow.audit import compare
from paperflow.core import ROOT, PaperError
from paperflow.export import zip_folder

SRC = r"""\documentclass{article}
\begin{document}
Study $x$, $y$ and $x$. See \cite{aa}.
\begin{equation} g(t) = 1 \end{equation}
\begin{tabular}{r} 25 \\ \end{tabular}
\end{document}
"""


@pytest.fixture
def two(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for path in (a, b):
        path.mkdir()
        (path / "main.tex").write_text(SRC)
        (path / "paper.bib").write_text("@misc{aa, title={Title}}")
    return a, b


def test_pristine_project_and_output_dir(two, tmp_path):
    a, b = two
    (b / "main.tex").write_text(SRC.replace("Study", "研究").replace("See", "见"))
    out = tmp_path / "out"
    out.mkdir()
    zip_folder(b, out / "project.zip")
    counts, issues = compare(a, out)
    assert not issues and counts["行内公式"] == 3 and counts["独立公式"] == 1
    assert counts["资源文件"] == 1 and counts["文献引用"] == 1
    assert main(["verify", str(a), str(out)]) == 0
    sample = ROOT / "examples/measurements.zip"
    assert compare(sample, sample)[0]["行内公式"] == 12


def test_different_formula_reference_table_and_resource(two):
    a, b = two
    (b / "main.tex").write_text(
        SRC.replace("$x$", "$X$", 1).replace("{aa}", "{ab}").replace("25", "22")
    )
    (b / "paper.bib").write_text("changed")
    _, issues = compare(a, b)
    assert len(issues) == 4
    assert any("行内公式" in s and "main.tex 第 3 行" in s for s in issues)
    assert main(["verify", str(a), str(b)]) == 1


def test_reordered_codes_and_missing_paths(two):
    a, b = two
    (b / "main.tex").write_text(SRC.replace("$x$, $y$", "$y$, $x$"))
    assert "顺序" in compare(a, b)[1][0]
    with pytest.raises(PaperError):
        compare(a, b / "missing.zip")


def test_single_files_may_use_different_names(tmp_path):
    a, b = tmp_path / "sample.tex", tmp_path / "translated.tex"
    a.write_text(SRC)
    b.write_text(SRC.replace("Study", "研究"))
    assert not compare(a, b)[1]
