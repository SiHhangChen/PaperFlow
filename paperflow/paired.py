"""A side-by-side PDF that preserves selectable text and original vector graphics."""

from __future__ import annotations

import math
from collections import Counter
from pathlib import Path

import pymupdf as fitz

from .core import PROTECTED, Document


def page_pairs(doc: Document, pages: list[int], target_pages: int) -> list[tuple[int, int]]:
    """Cover both ordered sequences. Only the shorter side may repeat pages."""
    if not pages or target_pages < 1:
        return []
    if len(pages) == target_pages:
        return list(zip(pages, range(1, target_pages + 1), strict=True))
    longer_original = len(pages) > target_pages
    long, short = sorted((len(pages), target_pages), reverse=True)
    source_index = {p: i for i, p in enumerate(pages)}
    counts = Counter()
    anchors = doc.metadata.get("locations", {})
    for i, b in enumerate(doc.blocks):
        key = str(i)
        a = anchors.get("original", {}).get(key)
        t = anchors.get("translated", {}).get(key)
        source = b.page or (a[0] if a else 0)
        if not t or source not in source_index:
            continue
        left, right = source_index[source], t[0] - 1
        counts[(left, right) if longer_original else (right, left)] += 1 + min(
            2, len(b.source) / 240
        )
    # Dynamic programming over the possible repeated page. A mild positional
    # preference disambiguates pages containing only figures or references.
    previous = {0: 0.0}
    parents = {}
    for x in range(long):
        scores = {}
        for y in range(max(0, x - (long - short)), min(short, x + 1)):
            prior = max((y, y - 1), key=lambda v: previous.get(v, -math.inf))
            parents[x, y] = prior
            drift = abs((x + 0.5) * short / long - (y + 0.5))
            scores[y] = previous.get(prior, -math.inf) + counts[x, y] - 0.55 * drift
        previous = scores
    pairs = []
    y = short - 1
    for x in range(long - 1, -1, -1):
        pairs.append((pages[x], y + 1) if longer_original else (pages[y], x + 1))
        y = parents[x, y]
    return list(reversed(pairs))


def paired_pdf(doc: Document, original: Path, translated: Path, dest: Path) -> None:
    """Import page content streams directly, without rasterizing the sheets."""
    navy = (0.10, 0.19, 0.33)
    blue = (0.14, 0.34, 0.83)
    grey = (0.35, 0.41, 0.52)
    with fitz.open(original) as src, fitz.open(translated) as tgt, fitz.open() as result:
        pages = doc.metadata.get("selected_pages") or list(range(1, len(src) + 1))
        if max(len(pages), len(tgt)) > 300:
            doc.warn("页数超过 300 页，已略过双页对照文件，可单独下载两份 PDF。")
            return
        pairs = page_pairs(doc, pages, len(tgt))
        right_label = "译文" if doc.translated else "重排"
        gap = 12
        header = 30
        height = 841.89
        for left_num, right_num in pairs:
            left = src[left_num - 1].rect
            right = tgt[right_num - 1].rect
            lw = height * min(2, max(0.35, left.width / max(left.height, 1)))
            rw = height * min(2, max(0.35, right.width / max(right.height, 1)))
            out = result.new_page(width=lw + rw + gap, height=height + header)
            out.draw_rect(
                fitz.Rect(0, 0, lw + rw + gap, header), fill=(0.961, 0.973, 0.992), color=None
            )
            out.draw_rect(
                fitz.Rect(lw, header, lw + gap, header + height),
                fill=(0.926, 0.943, 0.969),
                color=None,
            )
            for pdf, num, x, width, title, color in [
                (src, left_num, 0, lw, "原文", navy),
                (tgt, right_num, lw + gap, rw, right_label, blue),
            ]:
                out.draw_rect(fitz.Rect(x + 15, 10, x + 17.5, 20), color=None, fill=color)
                out.insert_text(
                    (x + 24, 18.75), title, fontname="china-s", fontsize=10, color=color
                )
                out.insert_text(
                    (x + 54, 18.4), f"{num}  /  {len(pdf)}", fontname="helv", fontsize=9, color=grey
                )
                if pdf is tgt:
                    out.insert_text(
                        (x + width - 65, 18.5),
                        "PaperFlow",
                        fontname="hebo",
                        fontsize=9.5,
                        color=navy,
                    )
                if pdf[num - 1].get_contents():
                    out.show_pdf_page(
                        fitz.Rect(x, header, x + width, header + height), pdf, num - 1
                    )
        bookmarks = []
        last_page = 0
        for i, b in enumerate(doc.blocks):
            if b.kind not in {"title", "heading"} or b.level > 2:
                continue
            point = doc.metadata.get("locations", {}).get("translated", {}).get(str(i))
            if point:
                page = next((k for k, (_, t) in enumerate(pairs, 1) if t == point[0]), None)
                if page and page >= last_page:
                    title = PROTECTED.sub(
                        lambda m, tokens=b.tokens: tokens[int(m[1])].text, b.value
                    ).strip()
                    if title:
                        bookmarks.append(
                            [2 if b.level == 2 and bookmarks else 1, title[:180], page]
                        )
                        last_page = page
        if bookmarks:
            result.set_toc(bookmarks)
        result.set_metadata({"title": doc.name + " · 原文与" + right_label, "creator": "PaperFlow"})
        result.save(dest, garbage=2, deflate=True)
        doc.metadata["page_pairs"] = pairs
