import pytest

from paperflow.compiler import update_refs
from paperflow.core import Block, PaperError, Token
from paperflow.inputs import find_main
from paperflow.latex import (
    clean_math,
    escape_tex,
    group_end,
    inject_cjk,
    parse_project,
    rendered_span,
    write_project,
)

PREAMBLE = r"""\documentclass{article}
\usepackage{amsmath}
\newcommand{\RR}{\mathbb{R}}
\newcommand\test[2]{#1 and #2}
\DeclareMathOperator{\Var}{Var}
\title[Short title]{A \textbf{useful} title with \(\RR\)}
\author{Ada Author \thanks{A grant for research}}
\begin{document}
"""


def project(tmp_path, main, others=None):
    src = tmp_path / "source"
    src.mkdir()
    for path, contents in {"paper.tex": main, **(others or {})}.items():
        dest = src / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(contents, encoding="utf-8")
    return src, parse_project(src, "test", tmp_path / "assets")


def wrap(body):
    return PREAMBLE + body + "\n" + r"\end{document}"


def test_project_offsets_and_opaque_math(tmp_path):
    s = wrap(r"""
\begin{abstract}Our result follows from $x^2$ and \citep[see][p. 2]{a,b}.\end{abstract}
% Comment in English. \input{missing}
\section[Short]{The \emph{main} result}\label{sec:test}
\input{nested/item}
\begin{align*}
f(x)&=x^2, \quad x\in\RR \\ % Leave this exact.
g(x)&=\text{constant}\label{eq:demo}
\end{align*}
\begin{verbatim}
test = "do not translate $this$"
\end{verbatim}
\begin{table}\caption{Table example}
\begin{tabular}{lr} Condition & Accuracy \\ A & $10$ \end{tabular}
\end{table}
\begin{thebibliography}{1}\bibitem{a} Author. Title.\end{thebibliography}
""")
    child = (
        r"See Figure~\ref{fig:demo}, \url{https://a.b}, and \(y\).\footnote{An extra observation.}"
    )
    src, doc = project(
        tmp_path, s, {"nested/item.tex": child, "extra.tex": "This document is not included."}
    )
    assert doc.main == "paper.tex"
    assert doc.macros[r"\RR"] == r"\mathbb{R}"
    assert doc.macros[r"\test"] == "#1 and #2"
    assert doc.metadata["files"] == ["nested/item.tex", "paper.tex"]
    assert doc.stats()["formulas"] == 4
    assert doc.stats()["references"] == 2
    assert not doc.warnings
    assert [b.kind for b in doc.blocks] == [
        "title",
        "abstract",
        "heading",
        "paragraph",
        "footnote",
        "formula",
        "caption",
        "table",
    ]
    for b in doc.blocks:
        raw = (src / b.file).read_text()[b.start : b.end]
        if b.translate:
            assert rendered_span(b) == raw
            b.target = "中文" + b.source
    write_project(doc, src, tmp_path / "out")
    tex = (tmp_path / "out/paper.tex").read_text()
    assert tex.count(r"\usepackage{xeCJK}") == 1
    assert tex.count("中文") == 4
    assert r"\title[Short title]{中文A \textbf{useful} title with \(\RR\)}" in tex
    assert "中文See Figure" in (tmp_path / "out/nested/item.tex").read_text()
    for env in ["align*", "verbatim", "thebibliography", "tabular"]:
        start = s.index(r"\begin{" + env + "}")
        end = s.index(r"\end{" + env + "}", start)
        assert s[start:end] in tex
    assert (src / "paper.tex").read_text() == s
    assert r"\author{Ada Author \thanks{A grant for research}}" in tex
    assert r"% Comment in English. \input{missing}" in tex
    assert r"\citep[see][p. 2]{a,b}" in tex


@pytest.mark.parametrize(
    "delim,body,kind",
    [
        ("$", r"x_{i} + 1", "paragraph"),
        ("$$", r"\sum_i \alpha_i", "formula"),
        (r"\(", r"\text{cost }\$20", "paragraph"),
        (r"\[", r"\sum_{k=1}^n k", "formula"),
    ],
)
def test_math_delimiters(tmp_path, delim, body, kind):
    end = {r"\(": r"\)", r"\[": r"\]"}.get(delim, delim)
    _, doc = project(tmp_path, wrap("Start. " + delim + body + end + " End."))
    assert doc.blocks[1 if kind == "paragraph" else 2].kind == kind
    if kind == "paragraph":
        assert doc.blocks[1].tokens[0].raw == delim + body + end
    else:
        assert doc.blocks[2].source == body


def test_nested_commands_and_braces(tmp_path):
    src, doc = project(
        tmp_path,
        wrap(r"""
\twocolumn[{\begin{abstract}An abstract in columns.\end{abstract}}]
This is \textbf{bold and \emph{nested} text} with \href{https://x.y}{a link} and
\custom[params]{secret key}{another key}{internal identifier}. \verb|code $ & { test| and more.
\lstinline[language=Python]|array[index]| works.
\begin{itemize}[leftmargin=*]\item[1.] English words.\end{itemize}
\begin{equation}a=b\label{eq:ab}\end{equation}
"""),
    )
    visible = " \n".join(b.source for b in doc.blocks if b.translate)
    assert "An abstract in columns." in visible
    assert "English words" in visible and "a link" in visible
    for hidden in (
        "https://",
        "secret key",
        "another key",
        "internal identifier",
        "code $",
        "array[index]",
        "language=Python",
        "leftmargin",
    ):
        assert hidden not in visible
    for b in doc.blocks:
        if b.translate:
            assert rendered_span(b) == (src / b.file).read_text()[b.start : b.end]
    assert "nested" in visible
    assert not doc.warnings


def test_subfiles_comments_and_single_token_definitions(tmp_path):
    src, doc = project(
        tmp_path,
        wrap(r"""
\newcommand\cmd[2]{fixed text #1, #2}
\def\other#1{fixed #1}
\input% comment after the command
  {part}
\include{part}
\input bare
\input{not-found}
\subfile{nested/section}
"""),
        {
            "part.tex": r"Unique text. \input{paper}",
            "nested/section.tex": r"\documentclass[../paper]{subfiles}\begin{document}Nested section.\end{document}",
            "bare.tex": "Bare input.",
        },
    )
    body = " ".join(b.source for b in doc.blocks)
    assert body.count("Unique text.") == 1
    assert "Nested section" in body and "Bare input" in body
    assert "fixed" not in body and "comment" not in body and "part" not in body
    assert doc.metadata["files"] == ["bare.tex", "nested/section.tex", "paper.tex", "part.tex"]
    assert len(doc.warnings) == 1 and "not-found" in doc.warnings[0]
    assert find_main(src) == "paper.tex"


def test_malformed_formula_preserves_tail(tmp_path):
    _, doc = project(tmp_path, wrap("A sentence. $x + y Missing delimiter in equation."))
    assert doc.warnings
    assert not any("Missing delimiter" in b.source for b in doc.blocks)


def test_scope_and_escaping():
    b = Block("paragraph", "⟦0⟧ Important", target="⟦0⟧重要", tokens=[Token("command", r"\large")])
    assert rendered_span(b) == r"\large 重要"
    b.target = "重要"
    with pytest.raises(PaperError):
        rendered_span(b)
    assert escape_tex(r"\input{t}_#%$&") == r"\textbackslash{}input\{t\}\_\#\%\$\&"
    assert escape_tex("^^") == r"\textasciicircum{}\textasciicircum{}"
    s = r"{first {group} \} and {" + "a% }\n" + "b}}tail"
    assert group_end(s, 0, len(s)) == len(s) - 4
    assert group_end("{unmatched", 0, 10) is None
    assert clean_math(r"x_1=y\label{e}") == "x_1=y"


def test_cjk_injection_and_main(tmp_path):
    existing = wrap("English").replace("{article}", "{ctexart}")
    assert inject_cjk(existing) == existing
    combined = wrap("English").replace(
        r"\begin{document}", r"\usepackage{graphicx, xeCJK, amsmath}\begin{document}"
    )
    assert inject_cjk(combined) == combined
    s = "% " + r"\begin{document}" + "\n" + wrap("English")
    assert inject_cjk(inject_cjk(s)) == inject_cjk(s)
    assert inject_cjk(s).index("xeCJK") > s.index(r"\author")
    src, doc = project(
        tmp_path, s, {"sample.tex": wrap("Template text."), "main.tex": "% " + wrap("No class.")}
    )
    assert find_main(src) == "paper.tex"
    assert find_main(src, "sample.tex") == "sample.tex"
    with pytest.raises(PaperError):
        find_main(src, "../local.tex")


def test_references(tmp_path):
    _, doc = project(tmp_path, wrap(r"See \ref{a} and \cite{b,c}."))
    update_refs(doc, r"\newlabel{a}{{10}{4}}\bibcite{b}{{1}{2000}}\bibcite{c}{17}")
    assert [t.text for t in doc.blocks[-1].tokens] == ["10", "1, 17"]


def test_math_labels_and_nested_auxiliaries(tmp_path):
    from paperflow.compiler import _aux_files

    src, doc = project(
        tmp_path,
        wrap(r"""
\section{Approach}\label{sec:method}
\begin{equation}
 y=\Var(x) % \label{ignored}
 \label{eq:variance}
\end{equation}
See \eqref{eq:variance} and \ref{sec:method}.
"""),
    )
    assert doc.macros[r"\Var"] == r"\operatorname{Var}"
    anchor = doc.metadata["anchors"]
    assert set(anchor) == {"sec:method", "eq:variance"}
    assert doc.blocks[anchor["sec:method"]].kind == "heading"
    main = src / "paper.aux"
    main.write_text(r"\@input{child.aux}\@input{../foreign.aux}")
    (src / "child.aux").write_text(
        r"\newlabel{eq:variance}{{2.1}{3}}\newlabel{sec:method}{{2}{3}}\@input{paper.aux}"
    )
    (tmp_path / "foreign.aux").write_text("outside")
    aux = _aux_files(main, src)
    assert "outside" not in aux and aux.count("eq:variance") == 1
    update_refs(doc, aux)
    assert doc.blocks[anchor["eq:variance"]].number == "(2.1)"
    assert [t.text for t in doc.blocks[-1].tokens] == ["2.1", "2"]
