"""Loopback-only job queue, with checkpointed jobs and no cloud credentials in the UI."""

from __future__ import annotations

import logging
import multiprocessing
import os
import re
import shutil
import signal
import threading
import time
import uuid
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr

from . import __version__, providers
from .compiler import available
from .core import (
    HOME,
    MAX_UPLOAD,
    MODELS,
    ROOT,
    STATIC,
    Cancelled,
    Document,
    PaperError,
    atomic_json,
    read_json,
)
from .inputs import arxiv_id
from .pipeline import EXPORTS, Options, edit, run
from .translation import engines

JOBS = HOME / "jobs"
SAMPLES = {"latex": "measurements.zip", "pdf": "measurements.pdf", "formula": "equation.png"}
LOG = logging.getLogger("uvicorn.error")
ACTIVE = {"running", "queued", "cancelling"}
tasks = ThreadPoolExecutor(max_workers=1, thread_name_prefix="paperflow")


def _render_worker():
    # Let the HTTP server handle Ctrl+C once on behalf of the whole application.
    signal.signal(signal.SIGINT, signal.SIG_IGN)


renders = ProcessPoolExecutor(
    max_workers=1, mp_context=multiprocessing.get_context("spawn"), initializer=_render_worker
)
guard = threading.RLock()
events: dict[str, threading.Event] = {}


def job_path(uid: str) -> Path:
    if not re.fullmatch("[a-f0-9]{32}", uid) or not (JOBS / uid / "status.json").is_file():
        raise HTTPException(404, "未找到此任务。")
    return JOBS / uid


def status(folder: Path):
    return read_json(folder / "status.json")


def update(folder: Path, **changes):
    with guard:
        data = status(folder)
        data.update(changes, updated=time.time())
        atomic_json(folder / "status.json", data)
        return data


def process(folder: Path, cancel: threading.Event, changes: list[dict]):
    def progress(percent: int, message: str):
        if cancel.is_set() and percent < 100:
            raise Cancelled("任务已停止。")
        update(folder, progress=percent, message=message, state="running")

    try:
        progress(1, "准备文件")
        opts = Options(**read_json(folder / "options.json"))
        opts.changes = changes
        result = run(folder / "upload", folder, folder / "out", opts, progress)
        update(
            folder,
            **result,
            state="done",
            progress=100,
            message="已完成",
            error="",
            revision=status(folder).get("revision", 0) + 1,
        )
    except Cancelled as exc:
        update(folder, state="done" if changes else "cancelled", message=str(exc), error=str(exc))
    except Exception as exc:
        if not isinstance(exc, PaperError):
            LOG.exception("Processing failed for job %s", folder.name)
        info = (
            str(exc) if isinstance(exc, PaperError) else "处理失败，请查看终端日志或检查输入文件。"
        )
        update(
            folder,
            state="done" if changes else "failed",
            error=info,
            message="未保存本次修改" if changes else "处理失败",
        )
    finally:
        with guard:
            if events.get(folder.name) is cancel:
                del events[folder.name]


def queue(folder: Path, changes: list[dict] | None = None):
    with guard:
        if folder.name in events:
            raise HTTPException(409, "此文档正在处理中。")
        event = events[folder.name] = threading.Event()
        data = update(folder, state="queued", message="等待处理", progress=0, error="")
        tasks.submit(process, folder, event, changes or [])
        return data


def raster(path: str, page_num: int, width: int, region: tuple[float, ...] | None = None) -> bytes:
    # Keep PDF rasterization independent of the queue's MuPDF and inference state.
    import io

    from .reflow import open_pdf
    from .vision import Rect, pdf_image

    with open_pdf(Path(path)) as pdf:
        if not 1 <= page_num <= len(pdf):
            raise PaperError("页码不存在。")
        page = pdf[page_num - 1]
        buffer = io.BytesIO()
        if region:
            crop = Rect(
                *(
                    v * s
                    for v, s in zip(region, (page.rect.width, page.rect.height) * 2, strict=True)
                )
            )
            if crop.width < 3 or crop.height < 3:
                raise PaperError("请框选完整的公式。")
            image = pdf_image(page, max_side=3000, scale=5, box=crop)
            image.save(buffer, format="PNG")
        else:
            image = pdf_image(page, max_side=2400, scale=width / max(1, page.rect.width))
            image.save(buffer, format="WEBP", quality=90)
        return buffer.getvalue()


@asynccontextmanager
async def lifespan(app: FastAPI):
    JOBS.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path in JOBS.glob("*/status.json"):
        if read_json(path).get("state") in ACTIVE:
            fallback = "done" if (path.parent / "out/document.json").exists() else "failed"
            update(
                path.parent,
                state=fallback,
                message="已中断",
                error="服务上次退出时任务中断，可以重新处理。",
            )
    yield
    for event in list(events.values()):
        event.set()


app = FastAPI(title="PaperFlow", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = request.headers.get("host", "")
    if not re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?", host, re.I):
        return JSONResponse({"detail": "仅允许本机访问。"}, 403)
    if request.method not in {"GET", "HEAD"}:
        origin = request.headers.get("origin")
        if (origin and origin not in {f"http://{host}", f"https://{host}"}) or request.headers.get(
            "x-paperflow"
        ) != "1":
            return JSONResponse({"detail": "请从本机 PaperFlow 页面提交。"}, 403)
        length = request.headers.get("content-length", "0")
        if not length.isdigit() or int(length) > MAX_UPLOAD + 1024**2:
            return JSONResponse({"detail": "请求体过大，文件不能超过 100 MB。"}, 413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self' data:; object-src 'none'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@app.exception_handler(PaperError)
async def bad_input(request, exc):
    return JSONResponse({"detail": str(exc)}, 400)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/info")
def info():
    service = providers.current().public()
    return {
        "version": __version__,
        "engines": engines(),
        "compiler": available(),
        "layout": (MODELS / "layout/model.onnx").is_file(),
        "math": (MODELS / "mfr/encoder_model.onnx").is_file(),
        "api_model": service["model"],
        "api_host": service["host"],
        "api": service,
        "gpu": (ROOT / ".tools/vulkan/llama_cpp/lib").is_dir()
        and Path("/dev/nvidia0").exists()
        and os.getenv("PAPERFLOW_DEVICE") != "cpu",
    }


class ApiDraft(BaseModel):
    base: str = Field(max_length=2048)
    model: str = Field("", max_length=256)
    key: SecretStr | None = None
    models: list[str] | None = Field(None, max_length=providers.MAX_MODELS)

    def provider(self, require_model=True):
        return providers.draft(
            self.base,
            self.model,
            self.key.get_secret_value() if self.key is not None else None,
            self.models,
            require_model,
        )


@app.exception_handler(RequestValidationError)
async def invalid_form(request, exc):
    # FastAPI's usual validation response can include the submitted input.
    if request.url.path.startswith("/api/settings/api"):
        return JSONResponse({"detail": "API 设置格式无效，请检查各栏内容。"}, 400)
    return await request_validation_exception_handler(request, exc)


@app.get("/api/settings/api")
def api_settings():
    return providers.current().public()


@app.put("/api/settings/api")
def set_api_settings(values: ApiDraft):
    provider = values.provider()
    providers.save(provider)
    return provider.public()


@app.delete("/api/settings/api")
def reset_api_settings():
    return providers.reset().public()


@app.post("/api/settings/api/models")
def api_models(values: ApiDraft):
    return {"models": providers.list_models(values.provider(False))}


@app.post("/api/settings/api/test")
def test_api(values: ApiDraft):
    provider = values.provider()
    providers.chat(provider, [{"role": "user", "content": "Reply only OK."}], timeout=35)
    return {"ok": True}


@app.get("/api/jobs")
def history():
    items = []
    for file in JOBS.glob("*/status.json"):
        try:
            items.append(read_json(file))
        except FileNotFoundError:
            continue
    return sorted(items, key=lambda item: -item["created"])


@app.get("/api/examples/{mode}")
def example(mode: str):
    if mode not in SAMPLES:
        raise HTTPException(404)
    return FileResponse(ROOT / "examples" / SAMPLES[mode], filename=SAMPLES[mode])


def submit(folder: Path, opts: Options, **metadata):
    atomic_json(folder / "options.json", asdict(opts))
    atomic_json(
        folder / "status.json",
        {
            "id": folder.name,
            "name": opts.filename,
            "mode": opts.mode,
            "engine": opts.engine,
            "api_model": opts.api_model,
            "created": time.time(),
            "state": "queued",
            "revision": 0,
            **metadata,
        },
    )
    return queue(folder)


@app.post("/api/jobs", status_code=202)
async def create(
    file: UploadFile | None = File(None),
    arxiv: str = Form(""),
    example: str = Form(""),
    engine: str = Form("auto"),
    api_model: str = Form(""),
    api_id: str = Form(""),
    mode: str = Form("auto"),
    pages: str = Form(""),
    main: str = Form(""),
    ocr: bool = Form(False),
    glossary: str = Form(""),
):
    if sum([file is not None, bool(arxiv.strip()), bool(example)]) != 1:
        raise PaperError("请选择一个文件或输入 arXiv 链接。")
    if example and example not in SAMPLES:
        raise PaperError("没有该示例。")
    ident = arxiv_id(arxiv) if arxiv.strip() else ""
    if len(glossary) > 40000 or len(main) > 500 or len(pages) > 1200:
        raise PaperError("设置内容过长。")
    name = (
        Path(file.filename or "paper.tex").name[:255]
        if file
        else (SAMPLES[example] if example else f"arXiv {ident}")
    )
    opts = Options(
        name,
        arxiv=ident,
        mode=mode,
        engine=engine,
        api_model=api_model,
        api_id=api_id,
        pages=pages,
        main=main,
        ocr=ocr,
        glossary=glossary,
    )
    opts.check()
    folder = JOBS / uuid.uuid4().hex
    folder.mkdir(mode=0o700, parents=True)
    try:
        if file:
            with (folder / "upload").open("wb") as dest:
                while chunk := await file.read(1024 * 1024):
                    if dest.tell() + len(chunk) > MAX_UPLOAD:
                        raise PaperError("文件不能超过 100 MB。")
                    dest.write(chunk)
                if not dest.tell():
                    raise PaperError("上传的文件为空。")
        elif example:
            shutil.copyfile(ROOT / "examples" / name, folder / "upload")
        return submit(folder, opts)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


@app.get("/api/jobs/{uid}")
def job(uid: str):
    return status(job_path(uid))


@app.post("/api/jobs/{uid}/retranslate", status_code=202)
def retranslate(
    uid: str, engine: str = Form(...), api_model: str = Form(""), api_id: str = Form("")
):
    """Start a clean job with the same local input. Leave all earlier edits intact."""
    with guard:
        previous = job_path(uid)
        meta = status(previous)
        if meta["state"] not in {"done", "cancelled", "failed"} or uid in events:
            raise HTTPException(409, "请等当前任务结束后再换模型。")
        if meta["mode"] == "formula" or not (previous / "upload").is_file():
            raise PaperError("此任务没有可重译的原始文档，请重新导入。")
        opts = Options(**read_json(previous / "options.json"))
        opts.engine, opts.api_model, opts.api_id = engine, api_model, api_id
        opts.changes = []
        opts.check()
        folder = JOBS / uuid.uuid4().hex
        folder.mkdir(mode=0o700)
        try:
            shutil.copyfile(previous / "upload", folder / "upload")
            return submit(folder, opts, original_job=uid)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise


class FormulaRegion(BaseModel):
    page: int = Field(ge=1)
    x0: float = Field(ge=0, le=1)
    y0: float = Field(ge=0, le=1)
    x1: float = Field(ge=0, le=1)
    y1: float = Field(ge=0, le=1)


@app.post("/api/jobs/{uid}/formulas", status_code=202)
def capture_formula(uid: str, selection: FormulaRegion):
    """Crop directly from the PDF at high resolution, never from the web thumbnail."""
    parent = job_path(uid)
    current = status(parent)
    pdf = parent / "out" / "original.pdf"
    if current["state"] != "done" or not pdf.is_file():
        raise HTTPException(409, "请先完成原文处理。")
    if selection.x1 <= selection.x0 or selection.y1 <= selection.y0:
        raise PaperError("选区无效，请重新框选。")
    region = (selection.x0, selection.y0, selection.x1, selection.y1)
    data = renders.submit(raster, str(pdf), selection.page, 0, region).result(timeout=30)
    opts = Options(f"第 {selection.page} 页公式.png", mode="formula", engine="none")
    folder = JOBS / uuid.uuid4().hex
    folder.mkdir(mode=0o700)
    try:
        (folder / "upload").write_bytes(data)
        return submit(
            folder, opts, parent={"id": uid, "page": selection.page, "name": current["name"]}
        )
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


@app.post("/api/jobs/{uid}/cancel")
def cancel(uid: str):
    folder = job_path(uid)
    with guard:
        event = events.get(uid)
        if event and status(folder)["state"] in ACTIVE:
            event.set()
            return update(folder, state="cancelling", message="正在停止")
        return status(folder)


@app.post("/api/jobs/{uid}/retry")
def retry(uid: str):
    folder = job_path(uid)
    with guard:
        if status(folder)["state"] not in {"failed", "cancelled"}:
            raise HTTPException(409, "任务无需重试。")
        return queue(folder)


class Change(BaseModel):
    index: int = Field(ge=0)
    token: int | None = Field(default=None, ge=0)
    text: str = Field(min_length=1, max_length=20000)


class Revision(BaseModel):
    revision: int
    changes: list[Change] = Field(min_length=1, max_length=500)


@app.patch("/api/jobs/{uid}", status_code=202)
def revise(uid: str, revision: Revision):
    folder = job_path(uid)
    with guard:
        current = status(folder)
        if current["state"] != "done" or revision.revision != current["revision"]:
            raise HTTPException(409, "此任务正在运行或已更新，请刷新后再修改。")
        changes = [c.model_dump() for c in revision.changes]
        edit(Document.load(folder / "out/document.json"), changes)
        return queue(folder, changes)


@app.delete("/api/jobs/{uid}")
def remove(uid: str):
    with guard:
        folder = job_path(uid)
        if uid in events:
            raise HTTPException(409, "请先停止任务。")
        shutil.rmtree(folder)
        return {"deleted": True}


@app.get("/api/jobs/{uid}/files/{file}")
def download(uid: str, file: str, download: bool = False):
    folder = job_path(uid)
    path = folder / "out" / file
    if file not in EXPORTS or not path.is_file():
        raise HTTPException(404, "文件尚未生成。")
    if file == "document.json" and not download:
        return FileResponse(path, media_type="application/json")
    return FileResponse(path, filename=file, media_type="application/octet-stream")


@app.get("/api/jobs/{uid}/assets/{file}")
def asset(uid: str, file: str):
    folder = job_path(uid)
    path = folder / "assets" / file
    if not re.fullmatch(r"[\w-]+\.png", file) or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/png")


@app.get("/api/jobs/{uid}/pages/{which}/{page_num}")
def preview(uid: str, which: str, page_num: int, width: int = 1340):
    folder = job_path(uid)
    path = folder / "out" / (which + ".pdf")
    if which not in ("original", "translated") or not path.is_file():
        raise HTTPException(404)
    width = max(140, min(width, 1900))
    data = renders.submit(raster, str(path), page_num, width).result(timeout=30)
    return Response(
        data, media_type="image/webp", headers={"Cache-Control": "private, max-age=3600"}
    )


app.mount("/static", StaticFiles(directory=STATIC), name="static")
