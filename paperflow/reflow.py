"""Fuse page detections, native glyphs and OCR into ordered, editable blocks."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz
from PIL import ImageDraw

from .core import MAX_PAGES, PROTECTED, Block, Document, PaperError, Progress, Token, marker, silent
from .export import safe_math
from .vision import Rect, Region, coverage, detect, ocr_lines, pdf_image, recognizer

COMPOUND_PREFIX = re.compile(
    r"\b(?:self|multi|state|non|pre|post|well|high|low|task|long|short|cross|semi|end|fine|zero|few|real)-$",
    re.I,
)


def center(box: Rect):
    return (box.x0 + box.x1) * 0.5, (box.y0 + box.y1) * 0.5


def inside(x: float, y: float, b: Rect, pad=0.0):
    return b.x0 - pad <= x <= b.x1 + pad and b.y0 - pad <= y <= b.y1 + pad


def bounds(box: Rect, page: Rect) -> list[float]:
    clipped = box & page
    return [round(v / s, 6) for v, s in zip(clipped, (page.width, page.height) * 2, strict=True)]


def envelope(items):
    result = Rect()
    for item in items:
        result |= item.box
    return result


def reading_order(items: list, width: float) -> list:
    """Split at wide titles/figures, then read columns top-to-bottom within each band."""

    def row_order(values):
        result = []
        for element in sorted(values, key=lambda i: (i.box.y0, i.box.x0)):
            index = len(result)
            while (
                index
                and abs(result[index - 1].box.y0 - element.box.y0) < 5
                and result[index - 1].box.x0 > element.box.x0
            ):
                index -= 1
            result.insert(index, element)
        return result

    if len(items) < 2:
        return items
    columns = [i for i in items if i.box.width >= 0.16 * width and i.box.width <= 0.50 * width]
    # A title can be a short single line. Require at least two overlapping text regions.
    best = (0, 0)
    for x in (width * p / 100 for p in (50, 48, 52, 46, 54, 44, 56, 40, 60)):
        left = [i for i in columns if i.box.x1 <= x + 2]
        right = [i for i in columns if i.box.x0 >= x - 2]
        overlap = sum(
            max(0, min(a.box.y1, b.box.y1) - max(a.box.y0, b.box.y0)) for a in left for b in right
        )
        if overlap > best[0]:
            best = (overlap, x)
    if best[0] < 24:
        return row_order(items)
    mid = best[1]
    spanners = row_order([i for i in items if i.box.x0 < mid - 3 and i.box.x1 > mid + 3])
    sides = sorted((i for i in items if i not in spanners), key=lambda i: center(i.box)[1])
    result = []
    index = 0
    for divider in spanners + [None]:
        stop = center(divider.box)[1] if divider else float("inf")
        a, b = [], []
        while index < len(sides) and center(sides[index].box)[1] < stop:
            current = sides[index]
            (a if center(current.box)[0] < mid else b).append(current)
            index += 1
        result.extend(row_order(a))
        result.extend(row_order(b))
        if divider:
            result.append(divider)
    return result


@dataclass
class Glyph:
    box: Rect
    text: str
    font: str = ""
    size: float = 0
    group: int = -1
    token: Token | None = None

    def __post_init__(self):
        self.x, self.y = center(self.box)


def native_text(page: fitz.Page) -> list[Glyph]:
    glyphs = []
    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    rotation = page.rotation_matrix
    for idx, block in enumerate(page.get_text("rawdict", flags=flags)["blocks"]):
        for line in block.get("lines", []):
            for span in line["spans"]:
                for char in span["chars"]:
                    text = unicodedata.normalize("NFKC", char["c"]).replace("\u00ad", "")
                    box = Rect(char["bbox"]) * rotation
                    if text and not box.is_empty:
                        glyphs.append(Glyph(box, text, span["font"], span["size"], idx))
                    elif text and glyphs and glyphs[-1].group == idx and box.width == 0:
                        # PDF fonts often map a single ligature glyph to 'f' + a
                        # zero-width 'i', 'f' or 'l'. Keep the full Unicode string.
                        glyphs[-1].text += text
                    if len(glyphs) > 100_000:
                        raise PaperError("页面包含过多字符，无法自动识别。")
    return glyphs


def refine_inline(region: Region, glyphs: list[Glyph], body: str) -> Rect:
    """A detector sometimes starts halfway through a function name in a mixed-font line."""
    b = Rect(region.box)
    near = [
        g
        for g in glyphs
        if b.y0 - 0.3 <= g.y <= b.y1 + 0.3
        and g.box.x1 > b.x0 - 100
        and g.box.x0 < b.x1 + 100
        and not g.text.isspace()
    ]
    if not near:
        return b
    fitted = [g for g in near if b.x0 <= g.x <= b.x1 and g.text not in ".,;:!?"]
    if not fitted:
        return b
    left = min(g.box.x0 for g in fitted)
    right = max(g.box.x1 for g in fitted)

    def mathfont(g):
        return g.font != body and re.search(r"CM(MI|R|SY|EX)|Math|Symbol|MTMI", g.font, re.I)

    for g in sorted(near, key=lambda g: -g.x):
        if g.x < left and left - g.box.x1 < 1.3 and mathfont(g) and g.text not in ",;":
            left = g.box.x0
    for g in sorted(near, key=lambda g: g.x):
        if g.x > right and g.box.x0 - right < 1.3 and mathfont(g) and g.text not in ".,;":
            right = g.box.x1
    if abs(b.x0 - left) < 2 or left < b.x0:
        b.x0 = left
    if abs(b.x1 - right) < 3 or right > b.x1:
        b.x1 = right
    return b


def fit_illustration(region: Region, glyphs: list[Glyph], layout: list[Region], page: Rect) -> Rect:
    """Extend clipped figure labels without including the neighbouring text column."""
    box = Rect(region.box)
    left, right = box.x0 - page.width * 0.03, box.x1 + page.width * 0.03
    for other in layout:
        line = other.box
        if line.y0 >= box.y1 or line.y1 <= box.y0:
            continue
        if line.x1 <= box.x0:
            left = max(left, line.x1 + 1)
        if line.x0 >= box.x1:
            right = min(right, line.x0 - 1)
    if glyphs:
        in_box = {g.group for g in glyphs if inside(g.x, g.y, box) and not g.text.isspace()}
        for g in glyphs:
            if (
                g.group in in_box
                and left <= g.x <= right
                and region.box.y0 - 1 <= g.y <= region.box.y1 + 1
            ):
                box |= g.box
    else:
        box.x0 = min(box.x0, max(left, box.x0 - 5))
        box.x1 = max(box.x1, min(right, box.x1 + 5))
    return box & page


def pdf_grid(page, box: Rect) -> dict | None:
    """Expose selectable data only when all native text survives extraction.

    Keep the PDF crop as the default view: text equivalence alone does not
    guarantee the detected boundaries between adjacent columns are correct.
    """
    try:
        words = page.get_text("words", clip=box)
        if not (4 <= len(words) <= 5000):
            return None

        def chars(text):
            return Counter(ch for ch in unicodedata.normalize("NFKC", text) if not ch.isspace())

        expected = chars("".join(w[4] for w in words))
        if "\ufffd" in expected:
            return None
        for layout in (False, True):
            found = page.find_tables(clip=box, use_layout=layout)
            for candidate in found.tables:
                r = Rect(candidate.bbox)
                if (
                    coverage(r, box) < 0.95
                    or coverage(box, r) < 0.5
                    or not (
                        2 <= candidate.row_count <= 500
                        and 2 <= candidate.col_count <= 80
                        and candidate.row_count * candidate.col_count <= 5000
                    )
                ):
                    continue
                values = candidate.extract()
                if any(v is None for row in values for v in row):
                    continue
                if chars("".join(v for row in values for v in row)) != expected:
                    continue
                rows = [
                    {
                        "cells": [
                            {
                                "parts": [{"value": v.strip()}],
                                "align": "right" if re.fullmatch(r"[-−+.,\d%±/ ]+", v) else "left",
                            }
                            for v in row
                        ]
                    }
                    for row in values
                ]
                return {"rows": rows, "columns": candidate.col_count, "head": 1, "uncertain": True}
    except (
        RuntimeError,
        AttributeError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        ArithmeticError,
        OSError,
    ):
        return None
    return None


def combine(
    layout: list[Region], math: list[Region], page: Rect, glyphs: list[Glyph]
) -> tuple[list[Region], list[Region]]:
    regions = []
    # Reject overlapping alternative labels but preserve contained captions when possible.
    for r in sorted(layout, key=lambda r: -r.score):
        if r.kind == "margin":
            if (
                r.box.width < 0.15 * page.width
                or r.box.height < 13
                or r.box.y0 < 0.10 * page.height
            ):
                continue
            r.kind = "footnote"
        if any(
            coverage(r.box, old.box) > 0.83
            or coverage(old.box, r.box) > 0.90
            and old.kind == r.kind
            for old in regions
        ):
            continue
        regions.append(r)
    figures = [r for r in regions if r.kind in {"figure", "table"}]
    for r in figures:
        r.box = fit_illustration(r, glyphs, regions, page)
    display = [r for r in regions if r.kind == "formula"]
    inline = []
    body = Counter(g.font for g in glyphs).most_common(1)
    body = body[0][0] if body else ""
    # Largest first: sometimes a whole equation and individual terms are both detected.
    for m in sorted(math, key=lambda r: -r.box.get_area()):
        if any(coverage(m.box, p.box) > 0.60 for p in figures + display + inline):
            continue
        if m.kind == "formula" and m.score >= 0.55:
            if any(
                coverage(m.box, t.box) > 0.70
                and t.kind == "paragraph"
                and t.box.height > m.box.height * 1.6
                for t in regions
            ):
                m.kind = "inline"
            else:
                display.append(m)
                regions.append(m)
                continue
        if m.kind == "inline" and (m.score >= 0.48 or m.box.width > page.width * 0.25):
            if glyphs:
                m.box = refine_inline(m, glyphs, body)
            inline.append(m)
    return regions, inline


def assign(glyphs: list[Glyph], regions: list[Region], page: Rect):
    """Assign every glyph once. Keep text the detector missed in native block order."""
    groups = defaultdict(list)
    extra = defaultdict(list)
    ranked = sorted(
        regions,
        key=lambda r: (r.kind not in {"formula", "table", "figure", "number"}, r.box.get_area()),
    )
    for g in glyphs:
        matches = [r for r in ranked if inside(g.x, g.y, r.box, 1.1)]
        if not g.token and re.search(r"CMEX|MathExtension|MSymbol", g.font, re.I):
            # TeX extension fonts use the top of a large fence as its baseline.
            # The PDF glyph center can land in the preceding line of prose.
            fence = next(
                (
                    r
                    for r in ranked
                    if r.kind == "formula"
                    and r.box.x0 - 1 <= g.x <= r.box.x1 + 1
                    and r.box.y0 - 1 <= g.box.y1 <= r.box.y1 + 1
                ),
                None,
            )
            if fence:
                matches = [fence]
        if not matches:
            # A detector may miss the first/last letters on lines of justified
            # text. Attach those to the same row instead of inventing a paragraph.
            nearby = [
                r
                for r in ranked
                if r.kind in {"paragraph", "caption", "footnote"}
                and r.box.y0 <= g.y <= r.box.y1
                and r.box.x0 - 0.045 * page.width <= g.x <= r.box.x1 + 0.045 * page.width
            ]
            if nearby:
                matches = [min(nearby, key=lambda r: min(abs(r.box.x0 - g.x), abs(r.box.x1 - g.x)))]
        if matches:
            groups[id(matches[0])].append(g)
        elif (
            0.055 * page.height < g.y < 0.95 * page.height
            and 0.065 * page.width < g.x < 0.935 * page.width
        ):
            extra[g.group].append(g)
    for group in extra.values():
        text = "".join(g.text for g in group).strip()
        if (
            not text
            or re.fullmatch(r"[\s\d.–—-]+", text)
            or text.startswith("arXiv:")
            or len(text) < 3
            and not any(g.token for g in group)
        ):
            continue
        rect = envelope(group)
        if rect.height > 3.5 * rect.width and len(text) < 80:
            continue
        if text.count("�") > len(text) * 0.15:
            continue
        reg = Region("paragraph", rect, 0)
        regions.append(reg)
        groups[id(reg)] = group
    return groups


def lines_of(glyphs: list[Glyph]):
    lines = []
    for g in sorted(glyphs, key=lambda g: g.y):
        if not lines or g.y - lines[-1][0] > max(2, 0.44 * min(g.box.height, lines[-1][1])):
            lines.append([g.y, g.box.height, [g]])
        else:
            line = lines[-1]
            line[2].append(g)
            line[0] += (g.y - line[0]) / len(line[2])
            line[1] = max(line[1], g.box.height)
    return [sorted(line[2], key=lambda g: g.box.x0) for line in lines]


def paragraph(glyphs: list[Glyph]) -> tuple[str, list[Token]]:
    text = ""
    tokens = []
    for line in lines_of(glyphs):
        parts = []
        prev = None
        for g in line:
            if prev and g.box.x0 - prev.box.x1 > 0.19 * min(g.box.height, prev.box.height):
                parts.append(" ")
            if g.token:
                parts.append(marker(len(tokens)))
                tokens.append(g.token)
            else:
                parts.append(g.text.replace("⟦", "[").replace("⟧", "]"))
            prev = g
        value = re.sub(r"\s+", " ", "".join(parts)).strip()
        if not value:
            continue
        if text.endswith("-") and value[0].islower() and not COMPOUND_PREFIX.search(text):
            text = text[:-1] + value
        else:
            space = "" if text.endswith("-") or re.search(r"[\u3400-\u9fff]$", text) else " "
            text += (space if text else "") + value
    text = re.sub(r" +([,.;:!?])", r"\1", text)
    text = re.sub(r"(?<=[a-zA-Z])(?=⟦)|(?<=⟧)(?=[a-zA-Z])", " ", text)
    text = re.sub(r"(?<=[,;:])(?=[a-zA-Z])", " ", text)
    text = re.sub(r"(?<=[a-z])\.(?=[A-Z][a-z])", ". ", text)
    text = re.sub(r"(https?://[\w./-]+/) +([\w./-]+)", r"\1\2", text)
    # Numeric citations are as important to preserve in reflow as in LaTeX sources.
    all_tokens = []

    def capture(m):
        tok = tokens[int(m[1])] if m[1] is not None else Token("cite", m[0], m[0][1:-1])
        all_tokens.append(tok)
        return marker(len(all_tokens) - 1)

    text = re.sub(r"⟦(\d+)⟧|\[\s*\d+(?:\s*[,–-]\s*\d+)*\s*\]", capture, text)
    return text.strip(), all_tokens


def reference_entries(glyphs: list[Glyph], number: int, page: Rect) -> list[Block]:
    """Separate hanging-indent bibliography entries while preserving their actual bounds."""
    groups = []
    for line in lines_of(glyphs):
        prefix = "".join(g.text for g in line)[:25].lstrip()
        if not groups or re.match(r"\[\s*\d{1,5}\s*\]", prefix):
            groups.append([])
        groups[-1].extend(line)
    blocks = []
    for group in groups:
        text, tokens = paragraph(group)
        if not text:
            continue
        if (
            text.startswith(marker(0))
            and tokens
            and tokens[0].kind == "cite"
            and tokens[0].text.strip().isdigit()
        ):
            tokens[0].kind = "bibitem"
            tokens[0].text = tokens[0].text.strip()
        blocks.append(
            Block(
                "references",
                text,
                tokens=tokens,
                page=number,
                translate=False,
                bbox=bounds(envelope(group), page),
            )
        )
    return blocks


def select_pages(value: str, total: int) -> list[int]:
    if not value.strip():
        if total > MAX_PAGES:
            raise PaperError(f"本文共 {total} 页，请分段选择，每次最多处理 {MAX_PAGES} 页。")
        return list(range(1, total + 1))
    pages = set()
    for part in value.replace("，", ",").split(","):
        m = re.fullmatch(r"\s*(\d{1,6})\s*(?:[-–]\s*(\d{1,6}))?\s*", part)
        if not m:
            raise PaperError("页码格式有误，请按 1-5,8 这样的格式填写。")
        a, b = int(m[1]), int(m[2] or m[1])
        if not 1 <= a <= b <= total:
            raise PaperError(f"页码超出范围，当前 PDF 共 {total} 页。")
        pages.update(range(a, b + 1))
        if len(pages) > MAX_PAGES:
            raise PaperError(f"每次最多处理 {MAX_PAGES} 页。")
    return sorted(pages)


def join_continuations(blocks: list[Block]) -> list[Block]:
    """Translate a paragraph split by a page or column break as one unit."""
    result = []
    for b in blocks:
        prev = result[-1] if result else None
        if (
            not prev
            or prev.kind != "paragraph"
            or b.kind != "paragraph"
            or not b.bbox
            or not prev.bbox
        ):
            result.append(b)
            continue
        page, x0, y0, x1, y1 = (
            prev.continuations[-1] if prev.continuations else [prev.page, *prev.bbox]
        )
        left, top, right, _ = b.bbox
        next_column = (
            page == b.page
            and x1 <= left + 0.01
            and y1 - top > 0.25
            and y1 > 0.68
            and top < 0.42
            and min(x1 - x0, right - left) > 0.18
        )
        next_page = (
            page + 1 == b.page
            and y1 > 0.65
            and top < 0.34
            and not re.search(r"[.!?。！？:：]\s*$", prev.source)
        )
        if (
            not (next_column or next_page)
            or prev.translate != b.translate
            or len(prev.source) + len(b.source) > 3600
        ):
            result.append(b)
            continue
        offset = len(prev.tokens)
        value = PROTECTED.sub(lambda m, offset=offset: marker(int(m[1]) + offset), b.source)
        if prev.source.endswith("-") and value[:1].islower():
            prev.source = (
                prev.source if COMPOUND_PREFIX.search(prev.source) else prev.source[:-1]
            ) + value
        else:
            prev.source += (" " if not re.search("[\u3400-\u9fff]$", prev.source) else "") + value
        prev.tokens.extend(b.tokens)
        prev.continuations.append([b.page, *b.bbox])
    return result


def read_formula(page: fitz.Page, box: Rect, inline: bool, file: Path) -> Token:
    clip = box if inline else box + (-1.4, -1.4, 1.4, 1.4)
    image = pdf_image(page, max_side=2100, box=clip, scale=5.0 if inline else 3.5)
    image.save(file)
    tex, confidence = recognizer().read(image, 150 if inline else 420)
    if inline:
        tex = re.sub(r"[,.;:]\s*$", "", tex)
    if len(tex) > 2200 or confidence < 0.6 or not safe_math(tex):
        confidence = 0
    return Token("math", tex, tex, image=file.name, score=confidence)


def replace_formulas(
    page: fitz.Page,
    inline: list[Region],
    glyphs: list[Glyph],
    assets: Path,
    scanned: bool,
    image,
    progress,
) -> list[Glyph]:
    # Remove glyphs *only* where a math token (with its original crop) will be inserted.
    additions = []
    draw = ImageDraw.Draw(image) if scanned else None
    for i, r in enumerate(sorted(inline, key=lambda el: (el.box.y0, el.box.x0))):
        if i % 8 == 0:
            progress(i, len(inline))
        b = r.box
        if any(coverage(b, a.box) > 0.5 for a in additions):
            continue
        file = assets / f"p{page.number + 1}-i{i}.png"
        token = read_formula(page, b, True, file)

        def belongs(g, b=b):
            # Some embedded math fonts place the radical's bounding box above
            # the baseline. Its ink can be in a different PDF text row.
            if g.text == "√" and b.x0 - 1 <= g.x < b.x1 and b.y0 - 2 <= g.box.y1 <= b.y1:
                return True
            return inside(g.x, g.y, b)

        items = [g for g in glyphs if belongs(g)]
        # The original font map is more reliable than a neural decoder for single letters.
        raw = "".join(g.text for g in items).strip()
        if re.fullmatch(r"[a-zA-Z0-9]", raw):
            token.raw = token.text = raw
            token.score = 1.0
        if scanned:
            draw.rectangle(
                [
                    b.x0 * image.width / page.rect.width,
                    b.y0 * image.height / page.rect.height,
                    b.x1 * image.width / page.rect.width,
                    b.y1 * image.height / page.rect.height,
                ],
                fill="white",
            )
        else:
            glyphs = [g for g in glyphs if not belongs(g)]
        additions.append(Glyph(b, "", group=items[0].group if items else -1000 - i, token=token))
    if scanned:
        glyphs = [
            Glyph(b, text, group=i)
            for i, (b, text) in enumerate(ocr_lines(image, page.rect, [g.box for g in additions]))
        ]
    return glyphs + additions


def recognize_page(page: fitz.Page, assets: Path, doc: Document, progress, force_ocr=False):
    rect = page.rect
    if rect.is_empty or rect.width < 10 or rect.height < 10:
        raise PaperError(f"第 {page.number + 1} 页尺寸异常。")
    page_num = page.number + 1
    image = pdf_image(page)
    glyphs = [] if force_ocr else native_text(page)
    scanned = len(glyphs) < 14 or sum(g.text == "�" for g in glyphs) > 0.08 * len(glyphs)
    if scanned:
        doc.metadata["ocr_pages"].append(page_num)
        glyphs = []
    layout = detect(image, rect)
    # A full sheet scan is sometimes classified as a single illustration.
    if scanned:
        layout = [r for r in layout if not (r.kind == "figure" and coverage(rect, r.box) > 0.8)]
    regions, inline = combine(layout, detect(image, rect, True), rect, glyphs)
    if len(inline) > 200:
        doc.warn(f"第 {page_num} 页行内公式较多，超出 200 个的部分保留文字层。")
        inline = inline[:200]
    glyphs = replace_formulas(page, inline, glyphs, assets, scanned, image, progress)
    by_region = assign(glyphs, regions, rect)
    numbers = [r for r in regions if r.kind == "number"]
    rows = reading_order([r for r in regions if r.kind != "number"], rect.width)
    blocks = []
    for i, region in enumerate(rows):
        b, kind = region.box, region.kind
        info = {"page": page_num, "bbox": bounds(b, rect)}
        if kind in {"formula", "figure", "table"}:
            path = assets / f"p{page_num}-b{i}.png"
            if kind == "formula":
                tok = read_formula(page, b, False, path)
                number = ""
                candidate = min(
                    numbers,
                    key=lambda n: (
                        abs(center(n.box)[1] - center(b)[1])
                        + 0.03 * abs(center(n.box)[0] - center(b)[0])
                    ),
                    default=None,
                )
                if candidate and abs(center(candidate.box)[1] - center(b)[1]) < b.height / 2 + 6:
                    number, _ = paragraph(by_region[id(candidate)])
                    numbers.remove(candidate)
                blocks.append(
                    Block(
                        kind,
                        tok.text,
                        score=tok.score,
                        number=number,
                        image=tok.image,
                        translate=False,
                        **info,
                    )
                )
            else:
                crop = (b + (-1.4, -1.4, 1.4, 1.4)) & rect
                pdf_image(page, box=crop, scale=4 if kind == "table" else 3).save(path)
                grid = pdf_grid(page, crop) if kind == "table" and not scanned else None
                width = round(min(1.0, (crop.width / (0.76 * rect.width)) ** 0.75), 3)
                blocks.append(
                    Block(
                        kind,
                        image=path.name,
                        translate=False,
                        table=grid,
                        display_width=width,
                        **info,
                    )
                )
            continue
        entries = by_region[id(region)]
        text, tokens = paragraph(entries)
        if scanned:
            text = re.sub(r"(?<=⟧)\. +(?=[a-z])", ", ", text)
        if (
            not text
            or text.strip().isdigit()
            and (b.y1 > 0.9 * rect.height or b.y0 < 0.1 * rect.height)
        ):
            continue
        if re.fullmatch(r"arXiv:\s*[\w./:-]+.*", text) and b.width < 50:
            continue
        if kind == "paragraph" and region.score == 0 and len(text) < 140:
            if re.match(r"^(?:\d+\.?)+\s+[A-Z]|^(?:Abstract|References|Introduction)$", text):
                kind = "heading"
        if kind == "heading" and b.y0 > 0.88 * rect.height and len(text) > 65:
            kind = "footnote"
        if scanned and kind == "heading":
            text = re.sub(r"^(\d{1,2}(?:\.\d+)*)(?=[A-Z][a-z])", r"\1 ", text)
        if doc.metadata.get("bibliography") and (
            kind in {"caption", "title", "heading"}
            or b.y0 < 0.16 * rect.height
            and len(text) < 80
            and text[:1].isupper()
        ):
            doc.metadata["bibliography"] = False
            if kind == "paragraph":
                kind = "heading"
        if (
            kind == "heading"
            and page_num == 1
            and b.y0 < rect.height * 0.4
            and not any(a.kind == "title" for a in blocks)
            and not re.fullmatch("Abstract", text, re.I)
        ):
            kind = "title"
        if (
            page_num == 1
            and b.y0 < 0.55 * rect.height
            and (
                "@" in text
                or (
                    blocks and blocks[-1].kind == "title" and kind == "paragraph" and len(text) < 90
                )
            )
        ):
            kind = "authors"
        if kind == "footnote" and b.y0 > 0.95 * rect.height:
            continue
        translate = bool(re.search(r"[a-zA-Z]{2,}", text)) and kind != "authors"
        if kind == "heading" and re.fullmatch("references|bibliography|参考文献", text, re.I):
            doc.metadata["bibliography"] = True
        elif kind in ("heading", "title"):
            doc.metadata["bibliography"] = False
        elif (
            doc.metadata.get("bibliography")
            or re.match(r"^⟦0⟧ [A-Z].+", text)
            and len(tokens) >= 4
            and (all(t.kind == "cite" for t in tokens) and len(text) > 800)
        ):
            blocks.extend(reference_entries(entries, page_num, rect))
            continue
        level = 1 if kind == "heading" else 0
        if m := re.match(r"^(\d+(?:\.\d+)*)\s+", text):
            level = min(4, 1 + m[1].count("."))
        blocks.append(Block(kind, text, tokens=tokens, translate=translate, level=level, **info))
    if not blocks:
        # Keep even illegible or vector-only pages visible.
        path = assets / f"p{page_num}-page.png"
        pdf_image(page).save(path)
        doc.warn(f"第 {page_num} 页未检测到可读文字，保留整页图像。")
        blocks.append(
            Block("figure", image=path.name, translate=False, page=page_num, bbox=[0, 0, 1, 1])
        )
    return blocks


def open_pdf(path: Path) -> fitz.Document:
    try:
        pdf = fitz.open(path, filetype="pdf")
    except (RuntimeError, ValueError, fitz.FileDataError) as exc:
        raise PaperError("无法读取此 PDF，请检查文件是否完整。") from exc
    if not pdf.is_pdf or pdf.needs_pass or not pdf.page_count:
        pdf.close()
        raise PaperError("请提供未加密且包含页面的 PDF。")
    return pdf


def parse_pdf(
    src: Path,
    name: str,
    assets: Path,
    pages: str = "",
    force_ocr: bool = False,
    progress: Progress = silent,
) -> Document:
    doc = Document("pdf", name)
    assets.mkdir(parents=True, exist_ok=True)
    with open_pdf(src) as pdf:
        doc.pages = len(pdf)
        selected = select_pages(pages, doc.pages)
        doc.metadata = {"ocr_pages": [], "selected_pages": selected}
        for i, num in enumerate(selected):
            base = 4 + int(50 * i / len(selected))
            progress(base, f"解析 PDF 版面 · 第 {num} / {doc.pages} 页")

            def on_formula(index, total, base=base, num=num):
                progress(
                    base + int(40 * index / total / len(selected)),
                    f"识别第 {num} 页公式 · {index + 1} / {total}",
                )

            doc.blocks.extend(recognize_page(pdf[num - 1], assets, doc, on_formula, force_ocr))
        doc.metadata.pop("bibliography", None)
        doc.blocks = join_continuations(doc.blocks)
        citations = {}
        for i, b in enumerate(doc.blocks):
            if b.kind == "references" and b.tokens and b.tokens[0].kind == "bibitem":
                citations.setdefault(b.tokens[0].text, i)
        if citations:
            doc.metadata["bibliography_index"] = citations
    return doc
