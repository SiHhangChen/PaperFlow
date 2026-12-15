"""Relate TeX source lines and readable text to locations on the compiled sheets."""

from __future__ import annotations

import gzip
import logging
import posixpath
import re
import unicodedata
import zlib
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path

import pymupdf as fitz

from .core import PROTECTED, Block, Document
from .reflow import bounds
from .vision import Rect, pdf_image

LOG = logging.getLogger("paperflow.sync")
# A SyncTeX horizontal box is tagged with the file number and the input
# line active at shipout. Its positions and dimensions use scaled TeX points.
HBOX = re.compile(rb"\((\d+),(\d+)(?:,\d+)?:(-?\d+),(-?\d+):(-?\d+),(-?\d+),(-?\d+)")
PT = 72 / 72.27 / 65536
MAX_SYNC = 64 * 1024 * 1024


def lines_index(sync: Path, pdf: fitz.Document, sources: set[str]):
    records = defaultdict(list)
    if not sync.is_file():
        return records
    files = {}
    page = 0
    unit = 1
    magnification = 1000
    dx = dy = 0
    with gzip.open(sync, "rb") as f:
        remaining = MAX_SYNC
        while remaining > 0 and (line := f.readline(8192)):
            remaining -= len(line)
            if line.startswith(b"Input:"):
                _, tag, path = line.decode("utf-8", "replace").strip().split(":", 2)
                path = posixpath.normpath(path).removeprefix("/work/")
                if path in sources:
                    files[int(tag)] = path
            elif line.startswith(b"Magnification:"):
                magnification = int(line.split(b":")[1])
            elif line.startswith(b"Unit:"):
                unit = int(line.split(b":")[1])
            elif line.startswith(b"X Offset:"):
                dx = int(line.split(b":")[1])
            elif line.startswith(b"Y Offset:"):
                dy = int(line.split(b":")[1])
            elif line.startswith(b"{"):
                page = int(line[1:])
            elif line.startswith(b"}"):
                page = 0
            elif 0 < page <= len(pdf) and line.startswith(b"(") and (match := HBOX.match(line)):
                tag, row, x, y, w, h, d = map(int, match.groups())
                if tag not in files or w <= 0 or h + d <= 0:
                    continue
                scale = PT * unit * magnification / 1000
                if w * scale < 7 or (h + d) * scale < 3:
                    continue
                r = Rect(
                    (x + dx) * scale,
                    (y + dy - h) * scale,
                    (x + dx + w) * scale,
                    (y + dy + d) * scale,
                )
                if 0 < r.width < 2500 and 0 < r.height < 2000:
                    records[files[tag], row].append((page, r))
    return records


def compact(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", s).casefold() if c.isalnum())


class PrintedText:
    """Use actual lines for prose. A TeX paragraph can be tagged with its *next* line."""

    def __init__(self, pdf):
        chars = []
        self.starts = []
        self.lines = []
        self.tags = defaultdict(list)
        self.references = {}
        in_bibliography = False
        cursor = 0
        for page in pdf:
            entry = None
            previous = Rect()
            flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
            for b in page.get_text("dict", flags=flags)["blocks"]:
                for row in b.get("lines", []):
                    text = "".join(s["text"] for s in row["spans"]).strip()
                    box = Rect(row["bbox"])
                    if re.fullmatch(
                        r"(?:\d+\.?\s*)?(?:references|bibliography|参考文献)", text, re.I
                    ):
                        in_bibliography = True
                        entry = None
                    elif in_bibliography:
                        # A numbered bibliography is often split into separate PDF
                        # runs for italic titles, journal names and wrapped lines.
                        m = re.match(r"^\[(\d{1,5})\]\s*(.*)$", text)
                        if m and m[1] not in self.references:
                            entry = m[1]
                            self.references[entry] = m[2]
                        elif (
                            entry
                            and previous.y0 - 3 <= box.y0 <= previous.y1 + 6
                            and not text.isdigit()
                        ):
                            value = self.references[entry]
                            if len(value) < 2500:
                                space = "" if value.endswith("-") else " "
                                self.references[entry] = value + space + text
                        else:
                            entry = None
                        previous = box
                    if re.fullmatch(r"\([A-Za-z]?\d+(?:[.\-]\d+)*[a-z]?\)", text):
                        self.tags[page.number + 1].append((text, Rect(row["bbox"])))
                    string = compact(text)
                    if string:
                        chars.append(string)
                        self.starts.append(cursor)
                        self.lines.append((page.number + 1, Rect(row["bbox"])))
                        cursor += len(string)
            if cursor > 4_000_000:
                break
        self.text = "".join(chars)

    def equation_tag(self, page: int, box: Rect) -> str:
        """Only trust a standalone number aligned to an edge of this math box."""
        tags = [
            text
            for text, rect in self.tags.get(page, ())
            if box.y0 - 2 <= (rect.y0 + rect.y1) * 0.5 <= box.y1 + 2
            and min(abs(rect.x1 - box.x1), abs(rect.x0 - box.x0)) < 3
            and box.width > rect.width + 12
        ]
        return tags[0] if len(tags) == 1 else ""

    def find(self, text: str, hint=None):
        terms = [compact(s) for s in PROTECTED.sub("\0", text).split("\0")]
        terms = [x for x in terms if len(x) >= 3]
        if not terms:
            return
        offset = -1
        for term in terms[:4]:
            if len(term) <= 4 and len(terms) > 1 and any(len(s) > 5 for s in terms[:4]):
                continue
            length = min(24, len(term))
            needle = term[:length]
            offset = self.text.find(needle)
            if offset == -1 and length >= 12:
                needle = needle[:10]
                offset = self.text.find(needle)
            if offset != -1:
                break
        if offset == -1:
            return
        if len(needle) < 10 or hint:
            options = [offset]
            while len(options) < 30:
                pos = self.text.find(needle, options[-1] + 1)
                if pos == -1:
                    break
                options.append(pos)
            if hint:

                def distance(n):
                    page, box = self.lines[bisect_right(self.starts, n) - 1]
                    return (
                        abs(page - hint[0]) * 2000
                        + abs(box.y0 - hint[1].y0)
                        + 0.3 * abs(box.x0 - hint[1].x0)
                    )

                offset = min(options, key=distance)
            elif len(options) > 1 and len(needle) < 5:
                return
        first = bisect_right(self.starts, offset) - 1
        page, rect = self.lines[first]
        result = Rect(rect)
        # A split paragraph is anchored to its first page and column.
        last = terms[-1][-18:]
        end = self.text.find(last, offset, offset + int(1.5 * len(text)) + 45)
        if end >= 0:
            finish = bisect_right(self.starts, end + len(last) - 1)
            for index in range(first + 1, finish):
                num, line = self.lines[index]
                if num != page or line.y0 < rect.y0 - 12 or line.y0 > result.y1 + 26:
                    break
                if line.x0 > result.x1 + 12 or line.x1 < result.x0 - 12:
                    break
                result |= line
        return page, result


def by_line(b: Block, span: tuple[int, int], records, sizes, fallback=""):
    start, end = span
    if b.kind in ("formula", "table", "figure"):
        rows = range(end, max(start - 1, end - 250), -1)
    elif b.kind in ("heading", "caption"):
        rows = (end, start, end + 1)
    else:
        rows = (end + 1, end, start)
    for line in rows:
        candidates = []
        for page, box in records.get((b.file or fallback, line), []):
            size = sizes[page - 1]
            if box.width > size.width * 1.1 or box.height > size.height * 0.80:
                continue
            if b.kind not in {"figure", "table", "formula"} and box.height > 50:
                continue
            if b.kind == "table" and (box.height < 11 or box.width < 40):
                continue
            cropped = box & size
            if not cropped.is_empty:
                candidates.append((page, cropped))
        if candidates:
            pg, best = max(candidates, key=lambda t: t[1].get_area())
            if b.kind == "formula":
                for p, c in candidates:
                    if p == pg and c.width >= best.width * 0.70 and abs(c.y0 - best.y0) < 70:
                        best |= c
            return pg, best


def table_bounds(page, box: Rect, source: str) -> Rect:
    """SyncTeX can report a pre-resize box. Locate the actual full-length rules."""
    if not (
        (r"\toprule" in source and (r"\bottomrule" in source or r"\input" in source))
        or source.count(r"\hline") >= 2
    ):
        return box
    try:
        rules = []
        for path in page.get_cdrawings():
            r = Rect(path["rect"])
            if r.height > 2 or not (box.width * 0.65 <= r.width <= box.width * 1.08):
                continue
            if (
                box.y0 - 3 <= r.y0 <= box.y1 + 3
                and r.x0 >= box.x0 - 5
                and r.x1 <= box.x1 + 5
                and abs(r.x0 - box.x0) < box.width * 0.16
            ):
                rules.append(r)
        if len(rules) < 2:
            return box
        top, bottom = min(rules, key=lambda r: r.y0), max(rules, key=lambda r: r.y1)
        if (
            abs(top.x0 - bottom.x0) > 3
            or abs(top.x1 - bottom.x1) > 3
            or bottom.y1 - top.y0 < max(11, box.height * 0.55)
        ):
            return box
        return Rect(min(top.x0, bottom.x0), top.y0, max(top.x1, bottom.x1), bottom.y1) & page.rect
    except (RuntimeError, ValueError, KeyError, TypeError):
        return box


def index_locations(
    doc: Document,
    path: Path,
    sync: Path,
    assets: Path,
    translated: bool,
    line_map: list[tuple[int, int]] | None = None,
) -> None:
    """Locations are optional navigation data. Missing SyncTeX never prevents export."""
    which = "translated" if translated else "original"
    if not path.is_file():
        return
    try:
        with fitz.open(path) as pdf:
            if len(pdf) > 300 or len(doc.blocks) > 6000:
                return
            records = lines_index(sync, pdf, set(doc.metadata.get("files", [doc.main])))
            printed = PrintedText(pdf)
            if doc.mode == "latex" and not doc.metadata.get("printed_references"):
                entries = {
                    key: unicodedata.normalize("NFKC", value).strip()
                    for key, value in printed.references.items()
                    if len(value.strip()) > 8
                }
                if entries:
                    doc.metadata["printed_references"] = entries
            sizes = [page.rect for page in pdf]
            points = {}
            for i, b in enumerate(doc.blocks):
                lines = line_map[i] if line_map else (b.line, b.end_line or b.line)
                hit = by_line(b, lines, records, sizes, doc.main)
                if b.kind not in ("formula", "figure", "table"):
                    s = b.value if translated else b.source
                    hit = printed.find(s, hit) or hit
                if not hit:
                    continue
                page, box = hit
                if b.kind == "table" and doc.mode == "latex":
                    box = table_bounds(pdf[page - 1], box, b.source)
                if b.kind in {"table", "figure"} and not b.display_width and not translated:
                    b.display_width = round(min(1.0, box.width / (0.77 * sizes[page - 1].width)), 3)
                if doc.mode == "latex" and b.kind == "formula" and not b.number:
                    b.number = printed.equation_tag(page, box)
                if b.kind == "table" and not b.image and box.height >= 11 and box.width >= 40:
                    # The outer tabular hbox includes rules, math, and multirow headings.
                    name = f"table-{i}.png"
                    pdf_image(
                        pdf[page - 1], max_side=2400, scale=4.0, box=box + (-2, -2, 2, 2)
                    ).save(assets / name)
                    b.image = name
                points[str(i)] = [page, *bounds(box, sizes[page - 1])]
            doc.metadata.setdefault("locations", {})[which] = points
    except (
        OSError,
        EOFError,
        ValueError,
        RuntimeError,
        IndexError,
        OverflowError,
        zlib.error,
    ) as exc:
        LOG.warning("Could not build %s PDF index: %s", which, exc)
