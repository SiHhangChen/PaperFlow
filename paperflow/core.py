"""Shared document representation. Offsets always refer to the immutable input."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
MODELS = Path(os.getenv("PAPERFLOW_MODELS", ROOT / ".models")).resolve()
HOME = Path(os.getenv("PAPERFLOW_HOME", ROOT / ".paperflow")).resolve()
MAX_UPLOAD = 100 * 1024**2
MAX_PAGES = 150
MAX_UNPACKED = 300 * 1024**2
PROTECTED = re.compile(r"⟦(\d+)⟧")
Progress = Callable[[int, str], None]


def silent(percent: int, message: str) -> None:
    pass


class PaperError(Exception):
    """Expected error with a short, actionable message safe to show to the reader."""


class Cancelled(PaperError):
    pass


def atomic_json(path: Path, obj) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def marker(index: int) -> str:
    return f"⟦{index}⟧"


def valid_markers(original: str, result: str) -> bool:
    return PROTECTED.findall(original) == PROTECTED.findall(result) and not re.search(
        "[⟦⟧]", PROTECTED.sub("", result)
    )


@dataclass
class Token:
    kind: str  # math, cite, ref, command, symbol, url, ...
    raw: str  # exact source, restored verbatim
    text: str = ""  # human-readable representation for flow view
    image: str = ""  # optional crop for checking OCR
    score: float | None = None


@dataclass
class Block:
    kind: str
    source: str = ""
    target: str = ""
    tokens: list[Token] = field(default_factory=list)
    file: str = ""
    start: int = -1
    end: int = -1
    line: int = 0
    end_line: int = 0
    page: int = 0  # 1-based PDF page
    bbox: list[float] = field(default_factory=list)  # normalized [0,1]
    continuations: list[list[float]] = field(default_factory=list)  # [page,x0,y0,x1,y1]
    image: str = ""
    number: str = ""
    score: float | None = None
    edited: bool = False
    note: str = ""
    level: int = 0
    translate: bool = True
    table: dict | None = None
    display_width: float = 0.0  # fraction of the text column in reflowed views

    @property
    def value(self) -> str:
        return self.target or self.source

    def split(self, translated: bool = True):
        text = self.value if translated else self.source
        pos = 0
        for match in PROTECTED.finditer(text):
            if pos < match.start():
                yield text[pos : match.start()]
            yield self.tokens[int(match[1])]
            pos = match.end()
        if pos < len(text):
            yield text[pos:]

    @classmethod
    def load(cls, data: dict) -> Block:
        return cls(**{**data, "tokens": [Token(**t) for t in data.get("tokens", [])]})


@dataclass
class Document:
    mode: str
    name: str
    blocks: list[Block] = field(default_factory=list)
    main: str = ""
    pages: int = 0
    warnings: list[str] = field(default_factory=list)
    macros: dict[str, str] = field(default_factory=dict)
    translated: bool = True
    engine: str = "local"
    metadata: dict = field(default_factory=dict)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def stats(self) -> dict:
        return {
            "blocks": len(self.blocks),
            "translated": sum(
                bool(b.target) and b.target != b.source and b.translate for b in self.blocks
            )
            if self.translated
            else 0,
            "formulas": sum(
                (b.kind == "formula") + sum(t.kind == "math" for t in b.tokens) for b in self.blocks
            ),
            "figures": sum(b.kind in ("figure", "table") for b in self.blocks),
            "references": sum(t.kind in ("cite", "ref") for b in self.blocks for t in b.tokens),
            "pages": self.pages,
        }

    def save(self, path: Path) -> None:
        atomic_json(path, asdict(self))

    @classmethod
    def load(cls, path: Path) -> Document:
        data = read_json(path)
        data["blocks"] = [Block.load(b) for b in data["blocks"]]
        return cls(**data)
