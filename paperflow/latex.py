"""Conservative TeX scanner. Translate only ranges we can replace independently.
Unfamiliar commands with arguments stay opaque. This is not a TeX interpreter.
"""

from __future__ import annotations

import bisect
import re
import shutil
from pathlib import Path

from .core import Block, Document, PaperError, Token, marker, valid_markers
from .inputs import find_main, read_tex

COMMAND = re.compile(r"\\([a-zA-Z@]+\*?|.)", re.S)
SPECIAL = re.compile(r"[\\$%{}~&#^_⟦⟧]|\n[ \t\r]*\n(?:[ \t\r]*\n)*")
DOC_START = re.compile(r"\\begin\s*\{document\}")
MATH_ENVS = set(
    """
math displaymath equation eqnarray align alignat aligned alignedat split gather gathered
multline flalign subequations array matrix pmatrix bmatrix Bmatrix vmatrix Vmatrix cases
smallmatrix dcases numcases empheq IEEEeqnarray dmath dgroup breqn mathpar
""".split()
)
TABLE_ENVS = {
    "tabular",
    "tabularx",
    "tabulary",
    "longtable",
    "tblr",
    "longtblr",
    "NiceTabular",
    "NiceTabularX",
    "tabularray",
    "tabularkv",
}
BOX_ARGS = {
    "resizebox": 3,
    "scalebox": 2,
    "adjustbox": 2,
    "rotatebox": 2,
    "parbox": 2,
    "makebox": 1,
    "fbox": 1,
    "centerline": 1,
}
DIMENSION = (
    r"[+-]?\s*(?:(?:\d+(?:[.,]\d*)?|[.,]\d+)\s*(?:true\s*)?"
    r"(?:mm|cm|em|ex|pt|bp|dd|pc|cc|in|sp|mu|fil{1,3})\b|"
    r"(?:\d*(?:[.,]\d+)?\s*)?\\[A-Za-z@]+)"
)
SKIP = re.compile(r"[ \t]*" + DIMENSION + r"(?:\s*(?:plus|minus)\s*" + DIMENSION + r"){0,2}")
OPAQUE = TABLE_ENVS | set(
    """
thebibliography references bibliography verbatim Verbatim BVerbatim SaveVerbatim
lstlisting minted comment filecontents tikzpicture picture pspicture axis pgfpicture
tabular tabularx tabulary longtable tblr longtblr sidewaystable algorithm algorithmic
algorithm2e pseudocode code alltt forest tikzcd mathpartir luacode bytefield
""".split()
)
STRUCTURE = {
    "part": 1,
    "chapter": 1,
    "section": 1,
    "subsection": 2,
    "subsubsection": 3,
    "paragraph": 4,
    "subparagraph": 5,
}
TEXT_ARGS = {
    "title": "title",
    "subtitle": "heading",
    "abstract": "abstract",
    "caption": "caption",
    "subcaption": "caption",
    "captionof": "caption",
    "footnote": "footnote",
    "footnotetext": "footnote",
    "keywords": "paragraph",
    "icmltitle": "title",
    "titlerunning": "heading",
    "runningtitle": "heading",
    **{name: "heading" for name in STRUCTURE},
}
INLINE = set(
    """
emph textbf textit textsl textrm textnormal textsf textsc textup underline uline
sout hl mbox hbox makebox fbox enquote alert
""".split()
)
BOUNDARY = set(
    """
par item newpage clearpage maketitle appendix pagebreak noindent smallskip medskip bigskip
centering begin end vspace vskip input include subfile import subimport includefrom
subincludefrom label includegraphics includepdf bibliography bibliographystyle printbibliography
documentclass usepackage RequirePackage graphicspath PassOptionsToPackage setlength addtolength
setcounter newcounter addtocounter newtheorem newcommand renewcommand providecommand def let
gdef edef xdef DeclareMathOperator DeclareRobustCommand newenvironment renewenvironment
author authorrunning affiliation address email institute date thanks icmlauthor icmlaffiliation
pagestyle thispagestyle urlstyle hypersetup color definecolor fontsize rule iffalse fi else
""".split()
)
NO_ARGS = set(
    """
par newpage clearpage maketitle appendix pagebreak noindent smallskip medskip bigskip
centering bf it em rm tt sl bfseries itshape normalfont sffamily rmfamily ttfamily small normalsize large Large LARGE
huge Huge tiny footnotesize scriptsize raggedright raggedleft and And AND hfill vfill quad
qquad dots ldots cdots LaTeX TeX today relax fi else iftrue iffalse protect
""".split()
)
MULTI = {
    "newcommand": 2,
    "renewcommand": 2,
    "providecommand": 2,
    "DeclareRobustCommand": 2,
    "newenvironment": 3,
    "renewenvironment": 3,
    "def": 1,
    "gdef": 1,
    "xdef": 1,
    "edef": 1,
    "DeclareMathOperator": 2,
    "newtheorem": 2,
    "setlength": 2,
    "addtolength": 2,
    "setcounter": 2,
    "addtocounter": 2,
    "definecolor": 3,
    "PassOptionsToPackage": 2,
    "textcolor": 2,
    "href": 2,
    "colorbox": 2,
    "fontsize": 2,
    "rule": 2,
    "captionof": 2,
    "import": 2,
    "includefrom": 2,
    "subimport": 2,
    "subincludefrom": 2,
}
CITATION = re.compile(r"(?:[a-z]*cite[a-z]*|[a-z]*ref)$", re.I)
ESCAPES = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "#": r"\#",
    "$": r"\$",
    "%": r"\%",
    "&": r"\&",
    "_": r"\_",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def escape_tex(value: str) -> str:
    return "".join(ESCAPES.get(ch, ch) for ch in value)


def newline(text: str, start: int, limit: int) -> int:
    n = text.find("\n", start, limit)
    return limit if n == -1 else n + 1


def group_end(text: str, start: int, limit: int) -> int | None:
    """Position after a balanced group, ignoring escaped braces and comments."""
    left = text[start]
    right = {"{": "}", "[": "]"}[left]
    depth = 1
    i = start + 1
    while i < limit:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "%":
            i = newline(text, i, limit)
            continue
        if left == "[" and c == "{":
            i = group_end(text, i, limit) or limit
            continue
        if c == left:
            depth += 1
        elif c == right:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return None


def skip_space(text: str, pos: int, limit: int) -> int:
    while pos < limit:
        if text[pos] in " \t\r\n":
            pos += 1
        elif text[pos] == "%":
            pos = newline(text, pos, limit)
        else:
            break
    return pos


def arguments(text: str, pos: int, limit: int, count: int) -> tuple[int, list[tuple[int, int]]]:
    args = []
    while pos < limit and len(args) < count:
        i = skip_space(text, pos, limit)
        if i >= limit or text[i] not in "{[":
            break
        end = group_end(text, i, limit)
        if not end:
            break
        if text[i] == "{":
            args.append((i + 1, end - 1))
        pos = end
    return pos, args


def end_environment(text: str, name: str, pos: int, limit: int) -> tuple[int, int]:
    pattern = re.compile(r"\\(begin|end)\s*\{" + re.escape(name) + r"\}|(?<!\\)%[^\n]*")
    depth = 1
    for match in pattern.finditer(text, pos, limit):
        if match[1] is None:
            continue
        depth += 1 if match[1] == "begin" else -1
        if depth == 0:
            return match.span()
    return limit, limit


def math_end(text: str, start: int, limit: int, delim: str) -> int | None:
    closing = {r"\(": r"\)", r"\[": r"\]"}.get(delim, delim)
    pos = start + len(delim)
    while pos < limit:
        if text.startswith(closing, pos):
            return pos + len(closing)
        if text[pos] == "%":
            pos = newline(text, pos, limit)
        elif text[pos] == "\\":
            pos += 2
        else:
            pos += 1
    return None


def clean_math(text: str, env: str = "") -> str:
    text = re.sub(r"(?<!\\)%[^\n]*|\\label\s*\{[^{}]*\}", "", text).strip()
    simple = env.rstrip("*")
    if simple in {"align", "flalign", "eqnarray", "alignat", "IEEEeqnarray", "multline", "gather"}:
        aligned = "gathered" if simple in {"multline", "gather"} else "aligned"
        return r"\begin{" + aligned + "}" + text + r"\end{" + aligned + "}"
    if simple in {"array", "cases", "pmatrix", "matrix", "bmatrix", "aligned", "gathered"}:
        return "\\begin{" + env + "}" + text + "\\end{" + env + "}"
    return text


def plain_token(raw: str, name: str, args: list[str]) -> Token:
    if CITATION.fullmatch(name) and args:
        return Token("cite" if "cite" in name.lower() else "ref", raw, args[-1])
    if name in {"url", "path", "nolinkurl"} and args:
        return Token("url", raw, args[-1])
    if name in {"texttt", "verb", "lstinline"} and args:
        return Token("code", raw, args[-1])
    if name == "ensuremath" and args:
        return Token("math", raw, args[-1])
    if name in {"LaTeX", "TeX", "BibTeX"}:
        return Token("symbol", raw, name)
    if len(name) == 1:
        return Token("symbol", raw, name if name in "%$&{}#_" else " ")
    if name in {"dots", "ldots"}:
        return Token("symbol", raw, "…")
    return Token("command", raw, "" if name in NO_ARGS else name)


def image_width(command: str, ratio: float = 1.0, container: float = 1.0) -> float:
    """Estimate the author's requested width in a continuous text column."""
    sizes = []
    for key, quantity, unit in re.findall(
        r"\b(width|height|totalheight)\s*=\s*\{?\s*(\d*\.?\d*)\s*"
        r"(\\(?:textwidth|columnwidth|linewidth|textheight|hsize)|pt|bp|mm|cm|in|em|ex)\b",
        command,
    ):
        try:
            n = float(quantity or "1")
        except ValueError:
            continue
        scale = {
            r"\textwidth": 1,
            r"\textheight": 1.42,
            r"\linewidth": container,
            r"\columnwidth": container,
            r"\hsize": container,
            "pt": 1 / 430,
            "bp": 1 / 430,
            "mm": 1 / 152,
            "cm": 1 / 15.2,
            "in": 1 / 6,
            "em": 1 / 40,
            "ex": 1 / 86,
        }[unit]
        sizes.append(n * scale * (1 if key == "width" else ratio))
    if not sizes and (match := re.search(r"\bscale\s*=\s*(\d*\.?\d+)", command)):
        sizes.append(float(match[1]) * container)
    if not sizes:
        return container if container < 1 else 0.0
    return round(min(1.0, max(0.04, min(sizes))), 4)


class Scanner:
    def __init__(self, root: Path, doc: Document, assets: Path | None):
        self.root = root
        self.doc = doc
        self.assets = assets
        self.base = (root / doc.main).parent
        self.visited = set()
        self.images = {}
        self.graphic_paths = []
        self.text_defs = {}
        self.used_defs = set()
        self.size = 0

    def resolve(self, current: str, name: str, extensions: list[str]) -> Path | None:
        name = name.strip().strip('"')
        if not name or "\\" in name or name.startswith("/") or "\0" in name:
            return None
        for base in [self.base, (self.root / current).parent, *self.graphic_paths]:
            for ext in ["", *extensions]:
                path = (base / (name + ext)).resolve()
                if path.is_relative_to(self.root) and path.is_file():
                    return path
        return None

    def visit(self, path: Path, depth: int = 0, preamble: bool = False, kind: str = "paragraph"):
        if path in self.visited:
            return
        if depth > 48:
            raise PaperError("LaTeX 嵌套引用过深。")
        self.visited.add(path)
        file = path.relative_to(self.root).as_posix()
        s = read_tex(path)
        self.size += len(s)
        if self.size > 12_000_000:
            raise PaperError("参与翻译的 LaTeX 源码过大。")
        scanner = FileScanner(self, file, s, depth)
        if file == self.doc.main or re.search(r"\\documentclass\b", s):
            preamble = True
        scanner.scan(0, len(s), preamble=preamble, kind=kind)

    def image(self, file: str, name: str) -> str:
        if self.assets is None:
            return ""
        path = self.resolve(file, name, [".pdf", ".png", ".jpg", ".jpeg", ".PNG", ".JPG"])
        if not path:
            return ""
        if path in self.images:
            return self.images[path]
        import pymupdf
        from PIL import Image, ImageOps

        self.assets.mkdir(exist_ok=True)
        out = f"fig-{len(self.images) + 1}.png"
        try:
            if path.suffix.lower() == ".pdf":
                with pymupdf.open(path) as pdf:
                    page = pdf[0]
                    scale = min(2.5, 1800 / max(page.rect.width, page.rect.height, 1))
                    page.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).save(self.assets / out)
            else:
                with Image.open(path) as im:
                    if im.width * im.height > 60_000_000:
                        return ""
                    im.thumbnail((1800, 1800))
                    ImageOps.exif_transpose(im).convert("RGBA").save(self.assets / out)
        except (OSError, RuntimeError, ValueError, IndexError, Image.DecompressionBombError):
            return ""
        self.images[path] = out
        return out

    def populate_tables(self):
        from .tables import MAX_CHARS, parse_table, resolve_labels

        remaining = 6_000_000
        for block in self.doc.blocks:
            if block.kind != "table" or remaining <= 0:
                continue

            def read(name: str, current=block.file) -> str:
                nonlocal remaining
                path = self.resolve(current, name, [".tex"])
                if (
                    not path
                    or path.suffix.lower() not in {".tex", ".ltx", ".inc", ""}
                    or path.stat().st_size > min(remaining, MAX_CHARS)
                ):
                    raise ValueError
                text = read_tex(path)
                remaining -= len(text)
                return text

            remaining -= len(block.source)
            block.table = parse_table(block.source, self.doc.macros, read)
            if block.table:
                resolve_labels(block.table, {}, {})


class FileScanner:
    def __init__(self, owner: Scanner, name: str, source: str, depth: int):
        self.owner, self.doc, self.name, self.s = owner, owner.doc, name, source
        self.depth = depth
        self.lines = [i for i, c in enumerate(source) if c == "\n"]

    def add(self, kind: str, start: int, end: int, text: str = "", **kw):
        if len(self.doc.blocks) > 50000:
            raise PaperError("文档段落过多，请拆分处理。")
        self.doc.blocks.append(
            Block(
                kind,
                text,
                start=start,
                end=end,
                file=self.name,
                line=bisect.bisect_left(self.lines, start) + 1,
                end_line=bisect.bisect_left(self.lines, end) + 1,
                **kw,
            )
        )

    def label(self, key: str) -> None:
        """Associate a TeX label with a readable block, leaving numbering to TeX."""
        if not self.doc.blocks or not key or len(key) > 250:
            return
        b = self.doc.blocks[-1]
        if b.file == self.name and b.kind in {"heading", "formula", "caption", "table", "figure"}:
            self.doc.metadata.setdefault("anchors", {})[key] = len(self.doc.blocks) - 1

    def scan(self, lo: int, hi: int, kind="paragraph", level=0, preamble=False, nesting=0):
        if nesting > 24:
            raise PaperError("文档的标题或脚注嵌套过深。")
        s = self.s
        start = lo
        protected: list[tuple[int, int, Token]] = []
        in_abstract = False
        inline_ends = set()
        widths = [1.0]

        def flush(stop: int, resume: int):
            nonlocal start
            if not preamble and stop > start:
                a, b = start, stop
                while a < b and s[a].isspace():
                    a += 1
                while b > a and s[b - 1].isspace():
                    b -= 1
                pieces, tokens, pos = [], [], a
                for left, right, tok in protected:
                    if a <= left < right <= b:
                        pieces.extend([s[pos:left], marker(len(tokens))])
                        tokens.append(tok)
                        pos = right
                pieces.append(s[pos:b])
                value = "".join(pieces)
                letters = re.search(r"[a-zA-Z]{2,}", value) is not None
                if (
                    letters
                    or re.search("[\u3400-\u9fff]", value)
                    or any(t.kind in ("math", "ref", "cite", "url", "code") for t in tokens)
                ):
                    self.add(
                        "abstract" if in_abstract else kind,
                        a,
                        b,
                        value,
                        tokens=tokens,
                        level=level,
                        translate=letters,
                    )
            protected.clear()
            start = resume

        i = lo
        while i < hi:
            match = SPECIAL.search(s, i, hi)
            if not match:
                break
            i, j = match.span()
            c = s[i]
            if c in "%\n&":
                if c == "%":
                    j = newline(s, i, hi)
                flush(i, j)
            elif c == "$" or s.startswith((r"\(", r"\["), i):
                delim = ("$$" if s.startswith("$$", i) else "$") if c == "$" else s[i : i + 2]
                j = math_end(s, i, hi, delim)
                if j is None:
                    # Never submit the remainder of an unterminated equation to MT.
                    flush(i, hi)
                    self.doc.warn(f"{self.name} 中有未闭合的公式，已保留该范围的原文。")
                    return
                math = clean_math(s[i + len(delim) : j - len(delim)])
                if delim in ("$$", r"\["):
                    flush(i, j)
                    if not preamble:
                        self.add("formula", i, j, math, translate=False)
                else:
                    protected.append((i, j, Token("math", s[i:j], math)))
            elif c == "\\" and (cmd := COMMAND.match(s, i, hi)):
                name = cmd[1].removesuffix("*") or cmd[1]
                j = cmd.end()
                if name in {"vskip", "hskip", "kern", "mkern", "mskip"}:
                    if size := SKIP.match(s, j, hi):
                        j = size.end()
                        if name == "vskip":
                            flush(i, j)
                        else:
                            protected.append((i, j, Token("space", s[i:j], " ")))
                        i = j
                        continue
                # A box assignment does not print its contents. TeX projects
                # often prefetch all the institutional logos in a scratch box.
                if name == "setbox":
                    box = re.compile(
                        r"\s*(?:\d+|\\[\w@]+)\s*=?\s*\\(?:hbox|vbox|vtop)\s*(?=\{)"
                    ).match(s, j, hi)
                    if box and (stop := group_end(s, box.end(), hi)):
                        flush(i, stop)
                        i = stop
                        continue
                if name in {"verb", "lstinline", "mintinline"} and j < hi:
                    if name != "verb":
                        j = skip_space(s, j, hi)
                        if j < hi and s[j] == "[":
                            j = group_end(s, j, hi) or j
                        if name == "mintinline":
                            j, _ = arguments(s, j, hi, 1)
                        j = skip_space(s, j, hi)
                    if j >= hi:
                        flush(i, hi)
                        return
                    delim, a = s[j], j + 1
                    if delim == "{" and name != "verb":
                        j = group_end(s, j, hi) or hi
                    else:
                        stop = s.find(delim, a, newline(s, j, hi))
                        j = stop + 1 if stop >= 0 else newline(s, j, hi)
                    protected.append((i, j, Token("code", s[i:j], s[a : j - 1])))
                    i = j
                    continue
                if name == "twocolumn":
                    k = skip_space(s, j, hi)
                    if k < hi and s[k] == "[" and (stop := group_end(s, k, hi)):
                        flush(i, stop)
                        self.scan(k + 1, stop - 1, kind, level, preamble, nesting + 1)
                        j = stop
                    else:
                        flush(i, j)
                    i = j
                    continue
                if name == "\\":
                    if j < hi and s[j] == "[":
                        j = group_end(s, j, hi) or j
                    flush(i, j)
                    i = j
                    continue
                # TeX also accepts \newcommand\name[1]{...} and \def\name#1{...}.
                bare = ""
                if name in (
                    "newcommand",
                    "renewcommand",
                    "providecommand",
                    "DeclareRobustCommand",
                    "def",
                    "gdef",
                    "edef",
                    "xdef",
                ):
                    cursor = skip_space(s, j, hi)
                    if macro := COMMAND.match(s, cursor, hi):
                        bare, j = macro[0], macro.end()
                        if name.endswith("def"):
                            while j < hi and s[j] not in "{\n":
                                j += 1
                if name in NO_ARGS or (len(name) == 1 and not name.isalpha()):
                    count = 0
                elif name in BOX_ARGS:
                    count = BOX_ARGS[name]
                elif name in MULTI:
                    count = MULTI[name]
                elif (
                    name in BOUNDARY
                    or name in TEXT_ARGS
                    or name in INLINE
                    or CITATION.fullmatch(name)
                    or name in {"url", "path", "nolinkurl", "texttt", "ensuremath"}
                ):
                    count = 1
                else:
                    # An unknown command may take more than one argument. Do
                    # not expose its keys, lengths or file names to translation.
                    count = 64
                if bare:
                    count = 1
                if name == "item":
                    count = 0
                    k = skip_space(s, j, hi)
                    if k < hi and s[k] == "[":
                        j = group_end(s, k, hi) or j
                j, spans = arguments(s, j, hi, count)
                args = [s[a:b] for a, b in spans]
                if name == "input" and not args:
                    if f := re.match(r"[ \t]*([\w./-]+)", s[j:hi]):
                        args = [f[1]]
                        j += f.end()
                if (
                    name in BOX_ARGS
                    and len(spans) == BOX_ARGS[name]
                    and not preamble
                    and re.search(
                        r"\\(?:begin\s*\{|includegraphics\b|input\b|resizebox\b|adjustbox\b)",
                        args[-1],
                    )
                ):
                    flush(i, j)
                    self.scan(*spans[-1], kind, level, nesting=nesting + 1)
                elif name in {"begin", "end"} and args:
                    env = args[0]
                    simple = env.rstrip("*")
                    if name == "begin" and simple in MATH_ENVS | OPAQUE:
                        stop, after = end_environment(s, env, j, hi)
                        flush(i, after)
                        if not preamble and simple in MATH_ENVS:
                            self.add(
                                "formula", i, after, clean_math(s[j:stop], env), translate=False
                            )
                            if not env.endswith("*"):
                                body = re.sub(r"(?<!\\)%[^\n]*", "", s[j:stop])
                                for label in re.findall(r"\\label\s*\{([^{}]+)\}", body):
                                    self.label(label)
                        elif not preamble and simple in TABLE_ENVS:
                            self.add("table", i, after, s[i:after], translate=False)
                        j = after
                    else:
                        if name == "begin":
                            while (k := skip_space(s, j, hi)) < hi and s[k] == "[":
                                end = group_end(s, k, hi)
                                if not end:
                                    break
                                j = end
                            if simple in {
                                "minipage",
                                "multicols",
                                "wrapfigure",
                                "subfigure",
                                "subtable",
                                "adjustbox",
                                "spacing",
                                "list",
                            }:
                                j, box_args = arguments(
                                    s, j, hi, 2 if simple in {"wrapfigure", "list"} else 1
                                )
                                if simple in {"minipage", "subfigure", "wrapfigure", "subtable"}:
                                    width = s[slice(*box_args[-1])] if box_args else ""
                                    widths.append(
                                        image_width("width=" + width, container=widths[-1])
                                        or widths[-1]
                                    )
                        elif (
                            simple in {"minipage", "subfigure", "wrapfigure", "subtable"}
                            and len(widths) > 1
                        ):
                            widths.pop()
                        flush(i, j)
                        if env == "document":
                            if name == "end":
                                return
                            preamble = False
                        if env == "abstract":
                            in_abstract = name == "begin"
                elif name in TEXT_ARGS and spans:
                    flush(i, j)
                    if not preamble or name in {
                        "title",
                        "icmltitle",
                        "subtitle",
                        "abstract",
                        "keywords",
                        "runningtitle",
                        "titlerunning",
                    }:
                        key = args[-1].strip()
                        if key in self.owner.text_defs and TEXT_ARGS[name] in {
                            "title",
                            "caption",
                            "abstract",
                        }:
                            origin, span = self.owner.text_defs[key]
                            if key not in self.owner.used_defs:
                                self.owner.used_defs.add(key)
                                origin.scan(*span, TEXT_ARGS[name], nesting=nesting + 1)
                        else:
                            self.scan(
                                *spans[-1],
                                TEXT_ARGS[name],
                                STRUCTURE.get(name, 0),
                                nesting=nesting + 1,
                            )
                elif name in BOUNDARY:
                    flush(i, j)
                    if (
                        name
                        in {
                            "input",
                            "include",
                            "subfile",
                            "import",
                            "subimport",
                            "includefrom",
                            "subincludefrom",
                        }
                        and args
                    ):
                        filename = "/".join(args)
                        path = self.owner.resolve(self.name, filename, [".tex"])
                        if path is not None and path.suffix.lower() in {".tex", ".ltx", ".inc", ""}:
                            self.owner.visit(
                                path, self.depth + 1, preamble, "abstract" if in_abstract else kind
                            )
                        elif not path:
                            self.doc.warn(f"未找到子文件 {filename[:140]}，保留源引用。")
                    elif name == "label" and args and not preamble:
                        self.label(args[0])
                    elif name == "includegraphics" and args and not preamble:
                        image = self.owner.image(self.name, args[-1])
                        ratio = 1.0
                        if image:
                            from PIL import Image

                            with Image.open(self.owner.assets / image) as im:
                                ratio = im.width / max(1, im.height)
                        self.add(
                            "figure",
                            i,
                            j,
                            args[-1],
                            translate=False,
                            image=image,
                            display_width=image_width(s[i:j], ratio, widths[-1]),
                        )
                    elif name == "graphicspath" and args:
                        for rel in re.findall(r"\{([^{}]+)\}", args[0]):
                            path = (self.owner.base / rel).resolve()
                            if path.is_relative_to(self.owner.root):
                                self.owner.graphic_paths.append(path)
                    elif name == "DeclareMathOperator" and len(args) == 2:
                        if re.fullmatch(r"\\[A-Za-z]+", args[0]) and len(args[1]) < 250:
                            op = r"\operatorname*" if cmd[1].endswith("*") else r"\operatorname"
                            self.doc.macros[args[0]] = op + "{" + args[1] + "}"
                    elif name in {"newcommand", "renewcommand", "providecommand", "def"} and args:
                        macro = bare or args[0]
                        if re.fullmatch(r"\\[A-Za-z]+", macro) and len(args[-1]) < 250:
                            self.doc.macros[macro] = args[-1]
                        if (
                            preamble
                            and re.fullmatch(r"\\[A-Za-z]+", macro)
                            and "#" not in args[-1]
                            and re.search(r"[a-zA-Z]{2,}\s+[a-zA-Z]|[\u3400-\u9fff]", args[-1])
                        ):
                            self.owner.text_defs[macro] = (self, spans[-1])
                elif (
                    name in INLINE or name in {"href", "textcolor", "colorbox"} and len(args) == 2
                ) and spans:
                    j, closing = spans[-1]
                    inline_ends.add(closing)
                    protected.append((i, j, Token("command", s[i:j])))
                else:
                    token = plain_token(s[i:j], name, args)
                    if not args and token.kind == "command" and cmd[0] in self.doc.macros:
                        label = self.doc.macros[cmd[0]].replace(r"\xspace", "").strip()
                        if re.fullmatch(r"[\w.,+/%:~ \-]+", label):
                            token.text = label.replace("~", " ")
                    protected.append((i, j, token))
            elif c in "{}":
                if i in inline_ends:
                    protected.append((i, j, Token("command", c)))
                else:
                    # Bare groups are scope boundaries, e.g. {\small ...}.
                    flush(i, j)
            elif c == "~":
                protected.append((i, j, Token("space", "~", " ")))
            elif c in "⟦⟧":
                protected.append((i, j, Token("symbol", c, c)))
            else:
                flush(i, j)
            i = j
        flush(hi, hi)


def parse_project(folder: Path, name: str, assets: Path | None, main: str = "") -> Document:
    folder = folder.resolve()
    doc = Document("latex", name, main=find_main(folder, main))
    scanner = Scanner(folder, doc, assets)
    scanner.visit(folder / doc.main)
    scanner.populate_tables()
    doc.metadata["files"] = sorted(p.relative_to(folder).as_posix() for p in scanner.visited)
    if not doc.blocks:
        raise PaperError("没有找到可处理的正文。请检查主文件与子文件引用。")
    return doc


def document_start(s: str):
    return next(
        (
            m
            for m in DOC_START.finditer(s)
            if not re.search(r"(?<!\\)%", s[s.rfind("\n", 0, m.start()) + 1 : m.start()])
        ),
        None,
    )


def _guard_primitives(pre: str) -> str:
    # Keep line numbers and retain the original directive on pdfTeX.
    pre = re.sub(
        r"(?m)^([ \t]*)(\\(pdf(?:output|minorversion|compresslevel|objcompresslevel|gentounicode|inclusioncopyfonts))[ \t]*=?[ \t]*[0-9]+)(?=[ \t\r]*(?:%|$))",
        lambda m: m[1] + r"\ifdefined" + "\\" + m[3] + " " + m[2] + r"\fi",
        pre,
    )
    return re.sub(
        r"(?m)^([ \t]*)(\\DisableLigatures(?:\[[^\]\n]*\])?\{[^{}\n]*\})(?=[ \t\r]*(?:%|$))",
        lambda m: m[1] + r"\ifdefined\XeTeXversion\else " + m[2] + r"\fi",
        pre,
    )


def compatible_template(data: bytes) -> bytes:
    """Byte-preserving wrapper for legacy commands in user-supplied .cls/.sty files."""
    if b"\\pdf" not in data and b"\\DisableLigatures" not in data:
        return data
    return _guard_primitives(data.decode("latin1")).encode("latin1")


def adapt_templates(folder: Path) -> list[str]:
    changed = []
    for item in folder.rglob("*"):
        if item.suffix.lower() not in {".cls", ".sty"} or not item.is_file() or item.is_symlink():
            continue
        if item.stat().st_size > 8 * 1024**2:
            continue
        data = item.read_bytes()
        adjusted = compatible_template(data)
        if data != adjusted:
            item.write_bytes(adjusted)
            changed.append(item.relative_to(folder).as_posix())
    return sorted(changed)


def xelatex_compatible(s: str) -> str:
    """Guard stand-alone pdfTeX directives without changing line numbering."""
    marker = document_start(s)
    if not marker:
        return s
    pre = _guard_primitives(s[: marker.start()])
    pre = re.sub(
        r"(?m)^([ \t]*)(\\input\s*(?:\{glyphtounicode(?:\.tex)?\}|glyphtounicode(?:\.tex)?))(?=[ \t]*(?:%|$))",
        lambda m: m[1] + r"\ifdefined\pdfglyphtounicode " + m[2] + r" \fi",
        pre,
    )

    def driver(m):
        opts = m[2].split(",")
        keep = [s for s in opts if s.strip() != "pdftex"]
        return m[1] + ("[" + ",".join(keep) + "]" if keep else "") + m[3]

    pre = re.sub(
        r"(?m)^([ \t]*\\(?:usepackage|RequirePackage|documentclass)\s*)\[([^\]\n]+)\](\s*\{[^{}\n]+\})",
        driver,
        pre,
    )
    return pre + s[marker.start() :]


def inject_cjk(s: str) -> str:
    """Keep the author's document class, geometry and fonts wherever possible."""
    match = document_start(s)
    if not match:
        return s
    pre = s[: match.start()]
    packages = re.findall(
        r"\\(?:documentclass|usepackage|RequirePackage)\s*(?:\[[^]]*\])?\s*\{([^{}]+)\}",
        re.sub(r"%[^\n]*", "", pre),
    )
    if any(
        re.fullmatch(r"(?:ctex\w*|xeCJK)", name.strip())
        for group in packages
        for name in group.split(",")
    ):
        return s
    patch = r"""
% PaperFlow: compile this UTF-8 project with XeLaTeX.
% Preserve the metrics of legacy Times and Helvetica templates under fontspec.
\edef\PaperFlowRoman{\rmdefault}
\edef\PaperFlowSans{\sfdefault}
\def\PaperFlowTimes{ptm}
\def\PaperFlowHelvetica{phv}
\PassOptionsToPackage{no-math}{fontspec}
\usepackage{xeCJK}
\ifx\PaperFlowRoman\PaperFlowTimes
  \IfFontExistsTF{texgyretermes-regular.otf}{%
    \setmainfont[BoldFont=texgyretermes-bold.otf,ItalicFont=texgyretermes-italic.otf,
      BoldItalicFont=texgyretermes-bolditalic.otf]{texgyretermes-regular.otf}}{}
\fi
\ifx\PaperFlowSans\PaperFlowHelvetica
  \IfFontExistsTF{texgyreheros-regular.otf}{%
    \setsansfont[BoldFont=texgyreheros-bold.otf,ItalicFont=texgyreheros-italic.otf,
      BoldItalicFont=texgyreheros-bolditalic.otf]{texgyreheros-regular.otf}}{}
\fi
\setCJKmainfont[BoldFont=FandolSong-Bold.otf,ItalicFont=FandolKai-Regular.otf]{FandolSong-Regular.otf}
\setCJKsansfont[BoldFont=FandolHei-Bold.otf]{FandolHei-Regular.otf}
\setCJKmonofont{FandolFang-Regular.otf}
\AtBeginDocument{%
  \providecommand{\abstractname}{}\renewcommand{\abstractname}{摘要}%
  \providecommand{\figurename}{}\renewcommand{\figurename}{图}%
  \providecommand{\tablename}{}\renewcommand{\tablename}{表}%
  \providecommand{\refname}{}\renewcommand{\refname}{参考文献}%
  \providecommand{\bibname}{}\renewcommand{\bibname}{参考文献}%
  \providecommand{\contentsname}{}\renewcommand{\contentsname}{目录}%
  \emergencystretch=2em}
"""
    return pre + patch + s[match.start() :]


def rendered_span(b: Block) -> str:
    if not valid_markers(b.source, b.value):
        raise PaperError(f"{b.file} 第 {b.line} 行的公式或引用标识发生变化。")
    parts = []
    bare_command = False
    for part in b.split():
        value = escape_tex(part) if isinstance(part, str) else part.raw
        # XeTeX treats many Unicode letters, including Han characters, as
        # control-word characters. Restore the separator if MT removed it.
        if bare_command and value and value[0].isalpha():
            parts.append(" ")
        parts.append(value)
        bare_command = not isinstance(part, str) and bool(re.fullmatch(r"\\[A-Za-z@]+", value))
    return "".join(parts)


def write_project(doc: Document, source: Path, out: Path) -> list[tuple[int, int]]:
    """Write the translated tree and map original blocks to lines in the new files."""
    shutil.copytree(source, out, dirs_exist_ok=True)
    if doc.translated and (adapted := adapt_templates(out)):
        doc.metadata["adapted_templates"] = adapted
    grouped: dict[str, list[int]] = {doc.main: []}
    line_map = [(b.line, b.end_line or b.line) for b in doc.blocks]
    for index, b in enumerate(doc.blocks):
        grouped.setdefault(b.file, []).append(index)
    for name, blocks in grouped.items():
        s = read_tex(source / name)
        parts, pos, line = [], 0, 1
        for index in sorted(blocks, key=lambda x: doc.blocks[x].start):
            block = doc.blocks[index]
            if not 0 <= pos <= block.start < block.end <= len(s):
                raise PaperError("正文位置重叠，已停止回写。")
            before = s[pos : block.start]
            value = (
                rendered_span(block)
                if block.target and block.translate and block.target != block.source
                else s[block.start : block.end]
            )
            parts.extend([before, value])
            line += before.count("\n")
            line_map[index] = (line, line + value.count("\n"))
            line = line_map[index][1]
            pos = block.end
        parts.append(s[pos:])
        result = "".join(parts)
        if name == doc.main and doc.translated:
            compatible = xelatex_compatible(result)
            if compatible != result:
                doc.metadata["adapted_pdftex"] = True
                result = compatible
            patched = inject_cjk(result)
            if patched != result:
                offset = patched.count("\n") - result.count("\n")
                insertion = patched.index("% PaperFlow: compile this UTF-8 project")
                first = patched.count("\n", 0, insertion)
                for index in blocks:
                    start, end = line_map[index]
                    if start >= first:
                        line_map[index] = (start + offset, end + offset)
            result = patched
        if result != s:
            (out / name).write_text(result, encoding="utf-8")
    return line_map
