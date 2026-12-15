"""Read common LaTeX tables without executing commands or modifying the source."""

from __future__ import annotations

import html
import re
from collections.abc import Callable

from .core import PaperError
from .latex import COMMAND, arguments, group_end, math_end

MAX_CHARS = 256_000
MAX_COLS = 128
MAX_CELLS = 8000
INPUT = re.compile(r"\\input(?:\s*\{([^{}]+)\}|[ \t]+([\w./-]+))")
TRIM = re.compile(r"(?<!\\)%[^\n]*")
BREAK = re.compile(r"\\(?:\\\*?|tabularnewline\b|cr(?:cr)?\b)(?:[ \t]*\[[^\]\n]*\])?")
RULE = re.compile(
    r"\\(?:(?:toprule|midrule|bottomrule|hline|hdashline|addlinespace|morecmidrules)\b(?:\s*\[[^]\n]*\])?"
    r"|(?:cmidrule|cline|cdashline|hhline)\b(?:\s*\[[^]\n]*\])?(?:\s*\([^)]*\))?\s*\{[^{}]*\}"
    r"|(?:rowcolor|arrayrulecolor)\b(?:\s*\[[^]\n]*\])?\s*\{[^{}]*\}"
    r"|(?:endfirsthead|endhead|endfoot|endlastfoot|noalign)\b(?:\s*\{[^{}]*\})?)"
)
TEXT = {
    "%": "%",
    "&": "&",
    "_": "_",
    "$": "$",
    "#": "#",
    "{": "{",
    "}": "}",
    "~": "~",
    "\\": "\n",
    "newline": "\n",
    "linebreak": "\n",
    "quad": "\u2003",
    "qquad": "\u2003\u2003",
    ",": "\u2009",
    ";": "\u2005",
    "!": "",
    " ": " ",
    "cmark": "✓",
    "xmark": "✗",
    "checkmark": "✓",
    "crossmark": "✗",
    "texttimes": "×",
    "textendash": "–",
    "textemdash": "—",
    "ldots": "…",
    "dots": "…",
    "LaTeX": "LaTeX",
    "TeX": "TeX",
    "textbackslash": "\\",
    "textasciitilde": "~",
    "textgreater": ">",
    "textless": "<",
}
IGNORE = set(
    "small footnotesize scriptsize tiny normalsize large Large centering raggedright raggedleft "
    "arraybackslash sffamily rmfamily ttfamily normalfont xspace strut relax hfill noindent "
    "protect selectfont unskip null".split()
)
WRAPS = set(
    "textbf textit textmd textnormal textsf textrm texttt emph underline uline mathbf "
    "makecell thead mbox hbox textsc shortstack multicolumn multirow textcolor colorbox "
    "rotatebox resizebox scalebox smash text superscript subscript textsuperscript textsubscript "
    "textup enquote url href path cite citep citet citealt citealp ref eqref ensuremath ding num si SI".split()
)


def _unpack(source: str, read: Callable[[str], str] | None) -> str:
    """Expand only explicit row-file inputs, with a shared depth and output budget."""
    remaining, inputs = MAX_CHARS, 0

    def sub(s, depth):
        nonlocal remaining, inputs
        remaining -= len(s)
        if remaining < 0 or depth > 5:
            raise ValueError
        s = TRIM.sub("", s)

        def include(m):
            nonlocal inputs
            inputs += 1
            if read is None or inputs > 64:
                raise ValueError
            return sub(read(m[1] or m[2]), depth + 1)

        return INPUT.sub(include, s)

    return sub(source, 0)


def _columns(spec: str, depth=0) -> list[str]:
    if depth > 5:
        return []
    if "colspec" in spec:
        spec = spec.split("colspec", 1)[1].lstrip(" =")
        if spec.startswith("{"):
            spec = spec[1 : (group_end(spec, 0, len(spec)) or len(spec)) - 1]
    cols = []
    i = 0
    while i < len(spec):
        char = spec[i]
        if char in "[{":
            i = group_end(spec, i, len(spec)) or len(spec)
            continue
        if char == "\\":
            cmd = COMMAND.match(spec, i)
            i = cmd.end() if cmd else i + 1
            continue
        if char == "*":
            end, spans = arguments(spec, i + 1, len(spec), 2)
            if len(spans) == 2:
                number, group = (spec[a:b] for a, b in spans)
                if number.isdigit() and len(number) <= 3 and int(number) <= MAX_COLS:
                    cols.extend(_columns(group, depth + 1) * int(number))
                i = end
                continue
        elif char in "lLXpmbJ":
            cols.append("left")
        elif char in "rRSD":
            cols.append("right")
        elif char.isalpha():
            cols.append("center")
        if len(cols) > MAX_COLS:
            return []
        i += 1
    return cols


def _math(s: str, i: int):
    if s.startswith((r"\(", r"\["), i):
        delim = s[i : i + 2]
    elif s[i] == "$":
        delim = "$$" if s.startswith("$$", i) else "$"
    else:
        return None
    if after := math_end(s, i, len(s), delim):
        return s[i + len(delim) : after - len(delim)], after
    return None


def _rows(body: str):
    row = []
    start = pos = 0
    while pos < len(body):
        char = body[pos]
        if char == "{":
            pos = group_end(body, pos, len(body)) or len(body)
            continue
        if char in "$\\" and (equation := _math(body, pos)):
            pos = equation[1]
            continue
        if char == "&":
            row.append(body[start:pos])
            start = pos + 1
            if len(row) > MAX_COLS:
                raise ValueError
        elif char == "\\":
            if br := BREAK.match(body, pos):
                yield [*row, body[start:pos]]
                row = []
                start = pos = br.end()
                continue
            pos += 1
        pos += 1
    if row or body[start:].strip():
        yield [*row, body[start:]]


class Cell:
    """Build typed runs. Text never becomes trusted HTML or executable TeX."""

    def __init__(self, align: str, macros: dict[str, str]):
        self.macros = macros
        self.data = {"align": align, "parts": []}
        self.parts = self.data["parts"]
        self.uncertain = False
        self.budget = 12000

    def add(self, value: str, style: str = "", kind: str = "text"):
        if not value:
            return
        if (
            self.parts
            and kind == "text"
            and self.parts[-1].get("type", "text") == kind
            and self.parts[-1].get("style", "") == style
        ):
            self.parts[-1]["value"] += value
        else:
            run = {"value": value}
            if kind != "text":
                run["type"] = kind
            if style:
                run["style"] = style
            self.parts.append(run)

    def parse(self, text: str, style="", depth=0):
        self.budget -= len(text)
        if depth > 10 or self.budget < 0:
            raise ValueError
        pos = 0
        while pos < len(text):
            char = text[pos]
            if char in "$\\" and (eq := _math(text, pos)):
                self.add(eq[0], style, "math")
                pos = eq[1]
                continue
            if char == "{" and (end := group_end(text, pos, len(text))):
                self.parse(text[pos + 1 : end - 1], style, depth + 1)
                pos = end
                continue
            if char != "\\" or not (cmd := COMMAND.match(text, pos)):
                end = pos + 1
                while end < len(text) and text[end] not in "\\{$":
                    end += 1
                raw = text[pos:end].replace("~", " ").replace("''", "”").replace(chr(96) * 2, "“")
                self.add(re.sub(r"\s+", " ", raw).replace("---", "—").replace("--", "–"), style)
                pos = end
                continue
            name, pos = cmd[1].rstrip("*"), cmd.end()
            if name in TEXT:
                self.add(TEXT[name], style)
            elif name in IGNORE:
                continue
            elif name in ("bf", "bfseries", "it", "itshape", "em"):
                style = "bold" if name.startswith("bf") else "italic"
            elif name in {
                "color",
                "hspace",
                "vspace",
                "cellcolor",
                "label",
                "rule",
                "phantom",
                "hphantom",
                "vphantom",
                "raisebox",
                "fontsize",
            }:
                pos, _ = arguments(text, pos, len(text), 2 if name in {"rule", "fontsize"} else 1)
            elif name in WRAPS:
                count = (
                    3
                    if name in {"multirow", "multicolumn", "resizebox"}
                    else 2
                    if name in {"textcolor", "colorbox", "rotatebox", "scalebox", "href", "SI"}
                    else 1
                )
                pos, spans = arguments(text, pos, len(text), count)
                if len(spans) != count:
                    self.uncertain = True
                    continue
                args = [text[a:b] for a, b in spans]
                part = args[-1]
                if name in {"multicolumn", "multirow"}:
                    n = int(args[0].strip())
                    if not 1 <= n <= MAX_COLS:
                        raise ValueError
                    if name == "multicolumn":
                        self.data["colspan"] = n
                        self.data["align"] = (_columns(args[1]) or ["center"])[0]
                    else:
                        self.data["rowspan"] = n
                if name.startswith("cite"):
                    self.add(part, style, "cite")
                elif name in {"ref", "eqref", "ensuremath"}:
                    self.add(part, style, "math" if name == "ensuremath" else name)
                elif name == "ding":
                    self.add({"51": "✓", "52": "✓", "55": "✗", "56": "✗"}.get(part, part), style)
                else:
                    if name == "SI":
                        self.add(args[0] + " ", style)
                    next_style = {
                        "textbf": "bold",
                        "mathbf": "bold",
                        "textit": "italic",
                        "emph": "italic",
                        "underline": "underline",
                        "uline": "underline",
                        "texttt": "code",
                        "textsuperscript": "sup",
                        "textsubscript": "sub",
                    }.get(name, style)
                    self.parse(part, next_style, depth + 1)
            elif (value := self.macros.get(cmd[0])) and "#" not in value and cmd[0] not in value:
                self.parse(value, style, depth + 1)
            else:
                self.uncertain = True
                self.add(cmd[0], style)


def parse_table(
    source: str, macros: dict[str, str] | None = None, read: Callable[[str], str] | None = None
) -> dict | None:
    """Return an accessible table grid. Unknown structures retain their PDF rendering."""
    try:
        s = _unpack(source, read).strip()
        opening = re.match(r"\\begin\s*\{([^{}]*)\}", s)
        if not opening:
            return None
        env = opening[1]
        count = 2 if env in {"tabular*", "tabularx", "tabulary", "NiceTabularX", "tabularkv"} else 1
        start, spans = arguments(s, opening.end(), len(s), count)
        if len(spans) != count:
            return None
        align = _columns(s[slice(*spans[-1])])
        body = re.sub(r"\\end\s*\{" + re.escape(env) + r"\}\s*$", "", s[start:])
        if re.search(r"\\begin\s*\{(?:tabular|longtable|tblr)", body):
            return None
        # The first page header is sufficient for a continuous reading surface.
        if r"\endfirsthead" in body and r"\endhead" in body:
            body = body.split(r"\endfirsthead", 1)[0] + body.split(r"\endhead", 1)[1]
        body = re.sub(r"\\endhead\b.*?\\endlastfoot\b", r"\\midrule", body, flags=re.S)
        rows, occupied = [], {}
        cells = columns = head = 0
        uncertain = False
        for fields in _rows(body):
            prefix = []
            first = fields[0].strip()
            while match := RULE.match(first):
                prefix.append(match[0])
                first = first[match.end() :].lstrip()
            fields[0] = first
            if len(fields) == 1 and (not first or re.match(r"\\caption\b", first)):
                continue
            if len(rows) >= 1500:
                return None
            rule = any(re.match(r"\\(?:midrule|hline|hdashline|endhead)\b", p) for p in prefix)
            if rule and 0 < len(rows) <= 4 and not head:
                head = len(rows)
            row = {"cells": []}
            if rule:
                row["rule"] = True
            if any(p.startswith(r"\rowcolor") for p in prefix):
                row["tint"] = True
            col = 0
            for raw in fields:
                cells += 1
                if cells > MAX_CELLS or col >= MAX_COLS:
                    return None
                if occupied.get(col, 0) > len(rows) and not raw.strip():
                    col += 1
                    continue
                while occupied.get(col, 0) > len(rows):
                    col += 1
                cell = Cell(align[col] if col < len(align) else "center", macros or {})
                cell.parse(raw.strip())
                uncertain |= cell.uncertain
                xspan = cell.data.get("colspan", 1)
                yspan = cell.data.get("rowspan", 1)
                if col + xspan > MAX_COLS:
                    return None
                for x in range(col, col + xspan):
                    if occupied.get(x, 0) > len(rows):
                        return None
                    occupied[x] = len(rows) + yspan
                row["cells"].append(cell.data)
                col += xspan
            columns = max(columns, col)
            rows.append(row)
        if not rows or columns < 1:
            return None
        head = head or min(len(rows), max(c.get("rowspan", 1) for c in rows[0]["cells"]))
        return {"rows": rows, "columns": columns, "head": head, "uncertain": uncertain}
    except (PaperError, OSError, ValueError, IndexError, RecursionError, UnicodeError):
        return None


def resolve_labels(grid: dict, cites: dict, refs: dict):
    for row in grid["rows"]:
        for cell in row["cells"]:
            for part in cell["parts"]:
                kind = part.get("type")
                if kind == "cite":
                    part["label"] = (
                        "["
                        + ", ".join(
                            cites.get(k.strip(), k.strip()) for k in part["value"].split(",")
                        )
                        + "]"
                    )
                elif kind in {"ref", "eqref"}:
                    value = refs.get(part["value"], part["value"])
                    part["label"] = "(" + value + ")" if kind == "eqref" else value


def table_html(grid: dict) -> str:
    """HTML tables inside Markdown preserve row and column spans."""
    chunks = ["<table>"]
    for idx, row in enumerate(grid["rows"]):
        tag = "th" if idx < grid["head"] else "td"
        chunks.append("<tr>")
        for cell in row["cells"]:
            attrs = "".join(
                f' {k}="{cell[k]}"' for k in ("colspan", "rowspan", "align") if k in cell
            )
            content = []
            for run in cell["parts"]:
                text = html.escape(run.get("label", run["value"])).replace("\n", "<br>")
                if run.get("type") == "math":
                    text = "$" + text + "$"
                mark = {
                    "bold": "strong",
                    "italic": "em",
                    "code": "code",
                    "underline": "u",
                    "sup": "sup",
                    "sub": "sub",
                }.get(run.get("style"))
                content.append(f"<{mark}>{text}</{mark}>" if mark else text)
            chunks.append(f"<{tag}{attrs}>" + "".join(content) + f"</{tag}>")
        chunks.append("</tr>")
    chunks.append("</table>")
    return "\n".join(chunks)
