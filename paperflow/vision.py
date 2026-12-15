"""Local CPU inference for page layout, formula localization and image-to-TeX."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pymupdf as fitz
from PIL import Image, ImageOps

from .core import MODELS, PaperError

NAMES = (
    "heading",
    "paragraph",
    "margin",
    "figure",
    "caption",
    "table",
    "caption",
    "footnote",
    "formula",
    "number",
)
Rect = fitz.Rect


@dataclass
class Region:
    kind: str
    box: Rect
    score: float


def pdf_image(page: fitz.Page, max_side=2300, box: Rect | None = None, scale=3.0) -> Image.Image:
    box = (box or page.rect) & page.rect
    if box.is_empty or not all(math.isfinite(x) for x in box):
        raise PaperError("页面或选区为空，无法渲染。")
    zoom = min(scale, max_side / max(box.width, box.height))
    pix = page.get_pixmap(
        matrix=fitz.Matrix(zoom, zoom), clip=box, colorspace=fitz.csRGB, alpha=False, annots=False
    )
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def coverage(a: Rect, b: Rect) -> float:
    return (a & b).get_area() / max(0.01, a.get_area())


def session(model: str):
    import onnxruntime as ort

    ort.disable_telemetry_events()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.inter_op_num_threads = 1
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
    opts.log_severity_level = 3
    if not (MODELS / model).is_file():
        raise PaperError("未安装识别模型，请运行 python scripts/models.py。")
    return ort.InferenceSession(
        str(MODELS / model), sess_options=opts, providers=["CPUExecutionProvider"]
    )


@lru_cache(maxsize=2)
def detector(formulas: bool):
    return session("mfd/pix2text-mfd-1.5.onnx" if formulas else "layout/model.onnx")


def detect(image: Image.Image, page: Rect, formulas: bool = False) -> list[Region]:
    """Letterbox a page and undo the padding before joining detections to PDF spans."""
    side = 1472 if formulas else 1024
    scale = side / max(image.size)
    w, h = round(image.width * scale), round(image.height * scale)
    if not w or not h:
        return []
    x, y = (side - w) // 2, (side - h) // 2
    padded = Image.new("RGB", (side, side), (114,) * 3)
    padded.paste(image.resize((w, h), Image.Resampling.BILINEAR), (x, y))
    tensor = np.asarray(padded, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
    predictions = detector(formulas).run(None, {"images": tensor})[0][0]
    if formulas:
        predictions = predictions.T
        predictions = predictions[predictions[:, 4:].max(axis=1) > 0.38]
        conf = predictions[:, 4:].max(axis=1)
        kinds = predictions[:, 4:].argmax(axis=1)
        centers, half = predictions[:, :2], predictions[:, 2:4] / 2
        predictions = np.column_stack((centers - half, centers + half, conf, kinds))
        names = ("inline", "formula")
    else:
        names = NAMES
    results = []
    for x0, y0, x1, y1, score, idx in sorted(predictions, key=lambda row: -row[4]):
        if score < 0.32:
            break
        kind = names[int(idx)]
        box = (
            Rect(
                (x0 - x) * page.width / w,
                (y0 - y) * page.height / h,
                (x1 - x) * page.width / w,
                (y1 - y) * page.height / h,
            )
            & page
        )
        if box.is_empty or box.width < 2 or box.height < 2:
            continue
        if any(
            (formulas or prev.kind == kind) and coverage(box, prev.box) > 0.60 for prev in results
        ):
            continue
        results.append(Region(kind, box, float(score)))
    return results


def balanced(latex: str) -> bool:
    depth = 0
    for c in re.sub(r"\\.", "", latex):
        depth += (c == "{") - (c == "}")
        if depth < 0:
            return False
    return depth == 0


def clean_prediction(text: str) -> str:
    text = text.strip()
    if text.startswith("$$") and text.endswith("$$"):
        text = text[2:-2].strip()
    elif text.startswith("$") and text.endswith("$"):
        text = text[1:-1].strip()
    text = re.sub(r"\\(?:,|;|!|quad|qquad)\s*$", "", text)
    text = re.sub(r"\s+([_^])\s*|([_^])\s+", lambda m: m[1] or m[2], text)
    text = re.sub(r"([_^])\{ *([0-9A-Za-z]) *}", r"\1\2", text)
    text = re.sub(r" *([{}]) *", r"\1", text)
    # The tokenizer separates e.g. every digit of a constant and every letter
    # of \mathrm{}. Collapse only glue that cannot join two TeX commands.
    text = re.sub(r"(?<=\d) +(?=[\d.])|(?<=\.) +(?=\d)", "", text)
    text = re.sub(
        r"(?<!\\)(?<![A-Za-z])[a-zA-Z](?: +[a-zA-Z])+(?![A-Za-z])",
        lambda m: m[0].replace(" ", ""),
        text,
    )
    text = re.sub(r"(\.\s*){3}", r"\\ldots ", text)
    text = re.sub(r"\{\\mathrm\{\{([A-Za-z]+)\}\}\}", r"{\\mathrm{\1}}", text)
    return text.strip()


class MathRecognizer:
    def __init__(self):
        from tokenizers import Tokenizer

        self.encoder = session("mfr/encoder_model.onnx")
        self.decoder = session("mfr/decoder_model.onnx")
        self.tokenizer = Tokenizer.from_file(str(MODELS / "mfr/tokenizer.json"))

    def read(self, im: Image.Image, limit=384) -> tuple[str, float]:
        # This model uses a fixed square DeiT input, *not* padded aspect fit.
        gray = ImageOps.grayscale(im)
        crop = gray.point(lambda v: 255 if v < 195 else 0).getbbox()
        if not crop:
            return "", 0
        view = ImageOps.expand(im.crop(crop).convert("RGB"), border=3, fill="white")
        view = view.resize((384, 384), Image.Resampling.BICUBIC)
        pixels = np.asarray(view, dtype="float32").transpose(2, 0, 1)[None] / 127.5 - 1
        states = self.encoder.run(None, {"pixel_values": pixels})[0]
        tokens = [1]
        total = 0.0
        for _ in range(limit):
            logits = self.decoder.run(
                None,
                {"input_ids": np.array([tokens], dtype=np.int64), "encoder_hidden_states": states},
            )[0][0, -1]
            nxt = int(logits.argmax())
            total -= math.log(float(np.exp(logits - logits[nxt]).sum()))
            if nxt == 2:
                text = clean_prediction(self.tokenizer.decode(tokens[1:], skip_special_tokens=True))
                score = math.exp(total / len(tokens))
                return text, round(score, 4) if balanced(text) else 0.0
            tokens.append(nxt)
            if len(tokens) > 36 and len(set(tokens[-30:])) < 4:
                break
        return "", 0.0


@lru_cache(maxsize=1)
def recognizer() -> MathRecognizer:
    return MathRecognizer()


@lru_cache(maxsize=1)
def text_ocr():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(
        intra_op_num_threads=4, inter_op_num_threads=1, use_cls=False, max_side_len=2350
    )


@lru_cache(maxsize=1)
def english_ocr():
    if not (MODELS / "ocr/eng.traineddata").exists():
        return None
    try:
        from tesserocr import PSM, PyTessBaseAPI

        return PyTessBaseAPI(path=str(MODELS / "ocr"), lang="eng", psm=PSM.SINGLE_LINE)
    except (ImportError, RuntimeError):
        return None


def ocr_lines(image: Image.Image, page: Rect, formulas: list[Rect]) -> list[tuple[Rect, str]]:
    """Cut detected text lines at math boundaries *before* recognizing their contents."""
    engine = text_ocr()
    pixels = np.asarray(image)[:, :, ::-1].copy()
    lines, _ = engine(pixels, use_cls=False, use_rec=False)
    boxes, crops = [], []
    sx, sy = image.width / page.width, image.height / page.height
    for quad in lines or []:
        xs, ys = zip(*quad, strict=True)
        line = Rect(min(xs) / sx, min(ys) / sy, max(xs) / sx, max(ys) / sy) & page
        left = line.x0
        spans = []
        for formula in sorted(formulas, key=lambda b: b.x0):
            if not (
                line.y0 <= (formula.y0 + formula.y1) / 2 <= line.y1
                and left < formula.x1
                and line.x1 > formula.x0
            ):
                continue
            spans.append((left, formula.x0))
            left = formula.x1
        spans.append((left, line.x1))
        for x0, x1 in spans:
            if x1 - x0 < 1.5 or line.height < 1:
                continue
            box = Rect(x0, line.y0, x1, line.y1)
            crop = pixels[round(box.y0 * sy) : round(box.y1 * sy), round(x0 * sx) : round(x1 * sx)]
            if crop.size and crop.min() < 170:
                boxes.append(box)
                crops.append(crop.copy())
    if not crops:
        return []
    predictions, _ = engine.text_rec(crops)
    english = english_ocr()
    out = []
    for box, crop, (text, score) in zip(boxes, crops, predictions, strict=True):
        if english and len(text) > 3 and not re.search("[\u3400-\u9fff]", text):
            english.SetImage(Image.fromarray(crop[:, :, ::-1]))
            alternative = english.GetUTF8Text().strip()
            if (
                english.MeanTextConf() > 65
                and len(alternative) > 0.66 * len(text)
                and len(alternative) < 1.5 * len(text)
                and not (
                    score > 0.80
                    and re.search(r"\d", text)
                    and re.findall(r"\d", alternative) != re.findall(r"\d", text)
                )
            ):
                text = alternative
        text = re.sub(r"\b(Figure|Fig\.|Table|Equation|Section)\s*[|](?=\s+[a-z])", r"\1 1", text)
        if float(score) > 0.4 and text.strip():
            out.append((box, text))
    return out
