from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from .core import ROOT, PaperError


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="paperflow", description="LaTeX 翻译与 PDF 重排")
    sub = parser.add_subparsers(dest="command")
    server = sub.add_parser("serve", help="启动本机网页")
    server.add_argument("--port", default=8765, type=int)
    job = sub.add_parser("translate", help="处理源码文件、目录、arXiv 论文、PDF 或公式图片")
    job.add_argument("input")
    job.add_argument("-o", "--output", type=Path, help="输出目录，默认生成独立子目录")
    job.add_argument(
        "--engine", choices=["auto", "hy7", "hy", "local", "api", "none"], default="auto"
    )
    job.add_argument("--api-model", default="", help="仅在 --engine api 下覆盖已配置的模型 ID")
    job.add_argument("--mode", choices=["auto", "latex", "pdf", "formula"], default="auto")
    job.add_argument("--pages", default="", help="PDF 页码，如 1-5,8")
    job.add_argument("--main", default="", help="源码包内的 LaTeX 入口")
    job.add_argument("--glossary", type=Path, help="UTF-8 文本，每行 原词 = 译法")
    job.add_argument("--ocr", action="store_true", help="强制对 PDF 文字执行 OCR")
    job.add_argument("--no-compile", action="store_true", help="只生成可编辑源码和离线阅读页")
    check = sub.add_parser("verify", help="独立比对原始和译后 LaTeX 工程中的公式、引用及资源")
    check.add_argument("source", type=Path, help="原始源码包、目录或单文件")
    check.add_argument("translated", type=Path, help="输出目录、译后源码包或解压后的工程")
    check.add_argument("--main", default="", help="原始工程的入口文件")
    sub.add_parser("doctor", help="检查本地依赖")
    args = parser.parse_args(argv)
    if args.command in (None, "serve"):
        import uvicorn

        uvicorn.run(
            "paperflow.server:app",
            host="127.0.0.1",
            port=getattr(args, "port", 8765),
            access_log=False,
            proxy_headers=False,
        )
        return 0
    if args.command == "doctor":
        from .compiler import available, tex_bin
        from .core import MODELS
        from .translation import engines

        print("项目目录", ROOT)
        print("TeX 路径", tex_bin() or "未安装")
        print("隔离编译工具", "已安装" if available() else "缺少")
        print("翻译引擎", ", ".join(k for k, ready in engines().items() if ready))
        for file in [
            "layout/model.onnx",
            "mfd/pix2text-mfd-1.5.onnx",
            "mfr/encoder_model.onnx",
            "mfr/decoder_model.onnx",
            "ocr/eng.traineddata",
        ]:
            print(file, "已安装" if (MODELS / file).exists() else "缺少")
        return 0
    if args.command == "verify":
        from .audit import compare

        try:
            totals, differences = compare(args.source, args.translated, args.main)
        except (PaperError, OSError) as exc:
            print("核对失败", exc, file=sys.stderr)
            return 1
        print("原稿中提取到", "，".join(f"{kind} {n}" for kind, n in totals.items()))
        if differences:
            print(f"发现 {len(differences)} 类差异", file=sys.stderr)
            for message in differences[:12]:
                print("·", message, file=sys.stderr)
            return 1
        if totals.get("兼容适配模板"):
            print("核对通过。已核实 XeLaTeX 模板兼容改动，其余工程资源、受保护内容及其顺序一致。")
        else:
            print("核对通过。提取到的受保护内容、出现顺序及工程资源一致。")
        return 0
    from .inputs import arxiv_id
    from .pipeline import Options, run

    try:
        with tempfile.TemporaryDirectory(prefix="paperflow-") as temp:
            work = Path(temp)
            src, arxiv = Path(args.input).expanduser(), ""
            if not src.exists():
                arxiv = arxiv_id(args.input)
                src = work / "arxiv"
            name = arxiv.replace("/", "-") if arxiv else src.name
            out = args.output or Path("output") / (
                name if arxiv or src.is_dir() else Path(name).stem
            )
            if out.exists() and (not out.is_dir() or any(out.iterdir())):
                raise PaperError("目标目录非空，请指定新的输出目录，避免覆盖已有结果。")
            opts = Options(
                name,
                arxiv=arxiv,
                engine=args.engine,
                api_model=args.api_model,
                mode=args.mode,
                pages=args.pages,
                main=args.main,
                ocr=args.ocr,
                compile=not args.no_compile,
                glossary=args.glossary.read_text(encoding="utf-8") if args.glossary else "",
            )

            def report(percent, message):
                print(f"{percent:3}%  {message}", file=sys.stderr, flush=True)

            result = run(src.resolve(), work, out.resolve(), opts, report)
            for warning in result["warnings"]:
                print("提示", warning, file=sys.stderr)
            print("输出目录", out.resolve())
            print("生成文件", "  ".join(result["files"]))
            return 2 if opts.compile and "translated.pdf" not in result["files"] else 0
    except (PaperError, OSError) as exc:
        print("处理失败", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
