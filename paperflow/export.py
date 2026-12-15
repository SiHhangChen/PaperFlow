"""Downloadable, editable projects and offline readers."""

from __future__ import annotations

import base64
import html
import json
import re
import zipfile
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from .core import STATIC, Document, Token
from .latex import escape_tex
from .vision import balanced

# A PDF OCR result (or edited formula) is untrusted data. Only let a limited
# math vocabulary become TeX source; fall back to the original image otherwise.
MATH_COMMANDS = set(
    """
frac dfrac tfrac cfrac binom dbinom tbinom genfrac sqrt sum prod coprod int iint iiint iiiint
oint oiint oiiint lim limsup liminf min max inf sup arg det dim exp log ln lg mod bmod pmod
gcd Pr sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh coth deg ker hom
left right middle big Big bigg Bigg bigl bigr Bigl Bigr biggl biggr Biggl Biggr
bigm Bigm biggm Biggm above over atop choose limits nolimits mathop mathord operatorname
text textrm textbf textit textsf mathtt mathrm mathcal mathbb mathfrak mathsf mathit mathbf
boldsymbol bm rm bf it cal sf hbox mbox substack overset underset stackrel overline underline
overbrace underbrace widehat widetilde hat tilde vec bar dot ddot dddot ddddot acute grave
breve check mathring overrightarrow overleftarrow underleftarrow underrightarrow
alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa varkappa lambda
mu nu xi omicron pi varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi omega
Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega
infty partial nabla pm mp cdot cdots dots ldots ddots vdots times div ast star circ bullet
cdotp sim simeq approx asymp propto cong equiv ne neq le ge leq geq leqslant geqslant
ll gg lt gt prec succ preceq succeq in ni notin not subset supset subseteq supseteq
subsetneq supsetneq nsubseteq nsupseteq rightarrow leftarrow longrightarrow longleftarrow
leftrightarrow longleftrightarrow Rightarrow Leftarrow Leftrightarrow Longrightarrow
Longleftarrow Longleftrightarrow mapsto longmapsto to gets implies iff hookrightarrow
uparrow downarrow updownarrow nearrow searrow swarrow nwarrow leadsto models perp parallel
mid nmid nparallel vert Vert lvert rvert lVert rVert top bot circledast quad qquad enspace
hspace hskip jmath imath hbar ell wp Re Im forall exists nexists neg land lor wedge vee
cap cup bigcap bigcup bigwedge bigvee uplus setminus smallsetminus backslash emptyset
varnothing because therefore angle measuredangle prime degree triangle square Box triangleq
diamond checkmark dag ddag oplus otimes odot ominus oslash bigoplus bigotimes bigodot
aleph floor lfloor rfloor lceil rceil langle rangle lbrace rbrace lbrack rbrack
begin end arraystretch displaystyle textstyle scriptstyle scriptscriptstyle
mathbin mathrel mathopen mathclose mathpunct mathinner dotsb dotsc dotsm dotsi dotso
phantom vphantom hphantom smash strut negthinspace thinspace thickspace colon
""".split()
)
MATH_ENVS = {
    "aligned",
    "alignedat",
    "gathered",
    "cases",
    "array",
    "matrix",
    "pmatrix",
    "bmatrix",
    "Bmatrix",
    "vmatrix",
    "Vmatrix",
    "smallmatrix",
    "split",
}


def safe_math(tex: str) -> bool:
    if not tex.strip() or len(tex) > 4000 or not balanced(tex):
        return False
    without_escapes = re.sub(r"\\[^a-zA-Z]", "", tex)
    if re.search(r"[%#$\x00-\x08\x0e-\x1f]|(\^\^)", without_escapes):
        return False
    if not set(re.findall(r"\\([a-zA-Z]+)", without_escapes)) <= MATH_COMMANDS:
        return False
    environments = []
    for match in re.finditer(r"\\(begin|end)\b(?:\s*\{([A-Za-z]+)\})?", without_escapes):
        if match[2] not in MATH_ENVS:
            return False
        if match[1] == "begin":
            environments.append(match[2])
        elif not environments or environments.pop() != match[2]:
            return False
    return not environments


def human(tok: Token) -> str:
    if tok.kind in {"cite", "bibitem"}:
        return f"[{tok.text}]"
    if tok.kind == "ref" and tok.raw.startswith("\\eqref"):
        return f"({tok.text})"
    return tok.text


def portable_math(value: str, macros: dict[str, str]) -> str:
    """Inline simple math aliases in Markdown, which lacks the paper's preamble."""
    if not macros:
        return value

    def expand(match):
        alias = macros.get(match[0], "")
        if alias and "#" not in alias and safe_math(alias):
            return "{" + alias + "}"
        return match[0]

    return re.sub(r"\\[A-Za-z]+", expand, value)


def markdown(doc: Document, translated=True) -> str:
    sections = []
    for b in doc.blocks:
        if b.kind == "formula":
            value = b.value if translated else b.source
            if value:
                value = portable_math(value, doc.macros)
                if re.fullmatch(r"\([\w.\-]+\)", b.number) and r"\tag" not in value:
                    value += r" \tag{" + b.number[1:-1] + "}"
                sections.append("$$\n" + value + "\n$$")
            elif b.image:
                sections.append(f"![公式](assets/{b.image})")
        elif b.kind in ("table", "figure"):
            if b.table and (not b.table.get("uncertain") or not b.image):
                from .tables import table_html

                sections.append(table_html(b.table))
            elif b.image:
                sections.append(f"![{'图' if b.kind == 'figure' else '表'}](assets/{b.image})")
            elif b.source:
                sections.append("~~~latex\n" + b.source + "\n~~~")
        else:
            body = []
            for part in b.split(translated):
                if isinstance(part, str):
                    body.append(part)
                elif part.kind == "math":
                    tex = part.raw if doc.mode == "pdf" and not translated else part.text
                    tex = portable_math(tex, doc.macros)
                    body.append("$" + tex + "$" if tex else f"![公式](assets/{part.image})")
                else:
                    body.append(human(part))
            prefix = {
                "title": "# ",
                "heading": "#" * min(6, max(2, b.level + 1)) + " ",
                "caption": "> ",
                "abstract": "> ",
            }.get(b.kind, "")
            sections.append(prefix + "".join(body))
    if entries := doc.metadata.get("printed_references"):
        sections.append("## 参考文献" if translated and doc.translated else "## References")
        sections.extend(f"[{key}] {value}" for key, value in entries.items())
    return "\n\n".join(sections) + "\n"


REFLOW_STYLE = r"""\documentclass[11pt,a4paper]{article}
% Generated by PaperFlow. Compile with XeLaTeX. Math crops are retained in assets/.
\usepackage[left=27mm,right=27mm,top=25mm,bottom=26mm,headheight=15pt]{geometry}
\usepackage{amsmath,amssymb,mathtools,bm,graphicx,xcolor,adjustbox,fancyhdr}
\usepackage{xeCJK}
\usepackage[hidelinks,unicode]{hyperref}
\setCJKmainfont[BoldFont=FandolSong-Bold.otf,ItalicFont=FandolKai-Regular.otf]{FandolSong-Regular.otf}
\setCJKsansfont[BoldFont=FandolHei-Bold.otf]{FandolHei-Regular.otf}
\setCJKmonofont{FandolFang-Regular.otf}
\definecolor{pfnavy}{HTML}{183358}
\definecolor{pfgray}{HTML}{526078}
\pagestyle{fancy}
\fancyhf{}\fancyhead[L]{\sffamily\small\color{pfnavy}PaperFlow}
\fancyhead[R]{\sffamily\small\color{pfgray}\thepage}
\renewcommand{\headrulewidth}{0.25pt}
\setlength{\parindent}{0pt}
\setlength{\parskip}{.55em plus .15em minus .1em}
\linespread{1.2}
\emergencystretch=3em
\raggedbottom
\begin{document}
"""
FORMULA_STYLE = r"""\documentclass[border=10pt]{standalone}
\usepackage{amsmath,amssymb,mathtools,bm,graphicx}
\usepackage{xeCJK}
\setCJKmainfont{FandolSong-Regular.otf}
\begin{document}
"""
UNICODE = dict(
    zip(
        "αβγδεζηθικλμνξπρστυφχψω",
        "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi pi rho sigma tau upsilon phi chi psi omega".split(),
        strict=True,
    )
)
UNICODE.update(
    {
        "∞": "infty",
        "Δ": "Delta",
        "Σ": "Sigma",
        "∗": "ast",
        "∇": "nabla",
        "≤": "leq",
        "≥": "geq",
        "±": "pm",
        "×": "times",
        "∈": "in",
        "≠": "neq",
        "·": "cdot",
        "→": "to",
        "≈": "approx",
        "•": "bullet",
        "√": "surd",
        "∑": "sum",
        "∫": "int",
        "−": "minus",
        "†": "dagger",
        "‡": "ddagger",
    }
)


def prose(text: str) -> str:
    return "".join(
        (r"\(-\)" if c == "−" else "\\(\\" + UNICODE[c] + "\\)") if c in UNICODE else escape_tex(c)
        for c in text
    )


def inline_figure(image: str, inline: bool, width: float = 0.0, table: bool = False) -> str:
    options = r"height=1.06em" if inline else r"max width=.94\linewidth,max height=.46\textheight"
    if width and not inline:
        amount = min(0.99, max(0.58 if table else 0.08, width))
        height = ".72" if table else ".57"
        options = f"width={amount:.3f}" + r"\linewidth,max height=" + height + r"\textheight"
    macro = r"\includegraphics" if inline else r"\adjincludegraphics"
    result = macro + "[" + options + "]{assets/" + image + "}"
    return r"\raisebox{-.18em}{" + result + "}" if inline else result


def tex_reflow(doc: Document, use_images: bool = False, *, line_map=None) -> str:
    """Export OCR text as a real, single-column TeX project with replaceable math."""
    pieces = []
    special = doc.mode == "formula"
    bibliography = doc.metadata.get("bibliography_index", {})
    for index, b in enumerate(doc.blocks):
        if b.kind in ("figure", "table") and b.image:
            pieces.append(
                r"\begin{center}"
                + inline_figure(b.image, False, b.display_width, b.kind == "table")
                + r"\end{center}"
            )
            continue
        if b.kind == "formula":
            typeset = not use_images and b.score and safe_math(b.value)
            if special:
                pieces.append(
                    r"\(\displaystyle " + b.value + r"\)"
                    if typeset
                    else r"\includegraphics[width=14cm]{assets/" + b.image + "}"
                )
                continue
            if typeset:
                body = r"\adjustbox{max width=.87\linewidth}{$\displaystyle " + b.value + "$}"
            else:
                body = inline_figure(b.image, False)
            # Let amsmath place the original tag at the margin, including when
            # the recognized math is too large to share a line with its tag.
            tag = r"\tag*{" + prose(b.number) + "}" if b.number else ""
            pieces.append(
                r"\begin{equation*}\vcenter{\hbox{" + body + "}}" + tag + r"\end{equation*}"
            )
            continue
        text = []
        for part in b.split():
            if isinstance(part, str):
                text.append(prose(part))
            elif part.kind == "math":
                if not use_images and part.score and safe_math(part.text):
                    text.append(r"\(" + part.text + r"\)")
                else:
                    text.append(inline_figure(part.image, True))
            elif part.kind == "bibitem" and bibliography.get(part.text) == index:
                text.append(r"\hypertarget{pfref-" + str(index) + "}{" + prose(human(part)) + "}")
            elif part.kind == "cite" and bibliography:
                text.append("[")
                for part_text in re.split(r"(\d+)", part.text):
                    if part_text in bibliography:
                        dest = str(bibliography[part_text])
                        text.append(r"\hyperlink{pfref-" + dest + "}{" + prose(part_text) + "}")
                    else:
                        text.append(prose(part_text))
                text.append("]")
            else:
                text.append(prose(human(part)))
        body = "".join(text)
        if b.kind == "title":
            body = r"{\LARGE\color{pfnavy}\bfseries " + body + r"\par}"
        elif b.kind == "heading":
            level = ("section", "subsection", "subsubsection")[min(2, max(0, b.level - 1))]
            label = "".join(part if isinstance(part, str) else human(part) for part in b.split())
            body = (
                "\\"
                + level
                + "*{"
                + r"\color{pfnavy}"
                + body
                + r"}\addcontentsline{toc}{"
                + level
                + "}{"
                + escape_tex(label[:240])
                + "}"
            )
        elif b.kind == "references":
            body = r"{\small\color{pfgray}\parskip=.22em\hangindent=2em " + body + r"\par}"
        elif b.kind in {"caption", "footnote", "authors"}:
            body = r"{\small\color{pfgray} " + body + r"\par}"
        pieces.append(body)
    output = [FORMULA_STYLE if special else REFLOW_STYLE]
    line = output[0].count("\n") + 1
    for i, body in enumerate(pieces):
        b = doc.blocks[i]
        output.append(
            f"% Block {i + 1} · {b.kind}" + (f" · source page {b.page}" if b.page else "") + "\n"
        )
        line += 1
        end = line + body.count("\n")
        if line_map is not None:
            line_map.append((line, end))
        output.append(body + "\n\n")
        line = end + 2
    return "".join(output) + "\\end{document}\n"


def zip_folder(folder: Path, dest: Path) -> None:
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for file in sorted(folder.rglob("*")):
            if file.is_file() and not file.is_symlink():
                z.write(file, file.relative_to(folder).as_posix())


def data_url(path: Path, mime: str) -> str:
    return "data:" + mime + ";base64," + base64.b64encode(path.read_bytes()).decode("ascii")


@lru_cache(maxsize=1)
def standalone_dependencies() -> tuple[str, str]:
    katex = STATIC / "katex"
    styles = (katex / "katex.min.css").read_text()
    styles = re.sub(
        r"src:url\((?:\./)?(fonts/[\w.-]+\.woff2)\)[^;}]*",
        lambda m: "src:url(" + data_url(katex / m[1], "font/woff2") + ") format('woff2')",
        styles,
    )
    styles += "\n" + (STATIC / "reader.css").read_text()
    license_text = (katex / "LICENSE").read_text() + "\n" + (katex / "FONTS-LICENSE").read_text()
    scripts = (
        "/* KaTeX\n"
        + license_text
        + "*/\n"
        + (katex / "katex.min.js").read_text()
        + "\n;"
        + (STATIC / "reader.js").read_text()
    )
    return styles, scripts


def reader_html(doc: Document, assets: Path, dest: Path) -> None:
    styles, scripts = standalone_dependencies()
    body = (STATIC / "offline.html").read_text()
    payload = asdict(doc)
    payload["assets"] = {p.name: data_url(p, "image/png") for p in assets.glob("*.png")}
    content = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    output = body.replace("{{style}}", styles).replace("{{script}}", scripts)
    output = output.replace("{{name}}", html.escape(doc.name)).replace("{{payload}}", content)
    dest.write_text(output, encoding="utf-8")


def write_auxiliary(doc: Document, assets: Path, out: Path) -> None:
    (out / "paper.md").write_text(markdown(doc), encoding="utf-8")
    with zipfile.ZipFile(out / "markdown.zip", "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.write(out / "paper.md", "paper.md")
        z.writestr("original.md", markdown(doc, False))
        for img in sorted(assets.glob("*.png")):
            z.write(img, "assets/" + img.name)
    reader_html(doc, assets, out / "reader.html")
    doc.save(out / "document.json")
