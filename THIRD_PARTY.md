# 第三方组件与模型

PaperFlow 是独立的本地实现。产品使用场景参考了[幻觉翻译的功能介绍](https://hjfy.top/about)和[靠岸学术对 AI 排版的介绍](https://www.scholaread.cn/blog/?p=229)。本程序不需要这两个服务的账号或接口。

便携源码包包含应用代码、示例、测试和浏览器数学排版所需的 KaTeX 静态文件。TeX 发行版、Python 软件包及模型另行安装。下表列出主要组件及各自的来源，具体适用条件请查阅对应版本的许可文件。使用第三方模型、部署网络服务或分发软件时，需要分别核对各项授权。

| 功能 | 使用的组件和来源 |
| --- | --- |
| 英中轻量模型 | [Helsinki-NLP/opus-mt-en-zh](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh) 的 [Zoowr INT8 转换版](https://huggingface.co/Zoowr/opus-mt-en-zh-ct2-int8)。下载目录含 `mt/LICENSE`。推理使用 [CTranslate2](https://github.com/OpenNMT/CTranslate2) 和 [SentencePiece](https://github.com/google/sentencepiece) |
| 混元翻译 | 腾讯 [HY-MT1.5-1.8B-GGUF](https://huggingface.co/tencent/HY-MT1.5-1.8B-GGUF) 和 [HY-MT1.5-7B-GGUF](https://huggingface.co/tencent/HY-MT1.5-7B-GGUF)。使用 Q4_K_M 权重及 [llama-cpp-python](https://github.com/abetlen/llama-cpp-python) |
| 版面分析 | [DocLayout-YOLO](https://github.com/opendatalab/DocLayout-YOLO) 及 [anyformat 的 DocStructBench ONNX 转换版](https://huggingface.co/anyformat/doclayout-yolo-docstructbench)。上游代码仓库标注 AGPL-3.0，模型卡的条款需另行核对 |
| 公式识别 | Pix2Text [MFD 1.5](https://huggingface.co/breezedeus/pix2text-mfd-1.5) 和 [MFR 1.5](https://huggingface.co/breezedeus/pix2text-mfr-1.5)，使用 [ONNX Runtime](https://github.com/microsoft/onnxruntime) 及 [tokenizers](https://github.com/huggingface/tokenizers) |
| 文字 OCR | [RapidOCR](https://github.com/RapidAI/RapidOCR)、[Tesseract](https://github.com/tesseract-ocr/tesseract)、[tesserocr](https://github.com/sirfz/tesserocr) 和 [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast) 的英文数据 |
| PDF 处理 | [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html) 提供 GNU AGPL 和商业许可方案，图片处理使用 [Pillow](https://github.com/python-pillow/Pillow) |
| 原稿编译及重排 | [TeX Live](https://www.tug.org/texlive/)、[TinyTeX](https://github.com/rstudio/tinytex-releases)、[Fandol](https://ctan.org/pkg/fandol)、[TeX Gyre](https://ctan.org/pkg/tex-gyre)、XeLaTeX 等。各宏包和字体保留其自身条款。Linux 隔离依赖 [Bubblewrap](https://github.com/containers/bubblewrap) |
| 离线数学渲染 | [KaTeX](https://github.com/KaTeX/KaTeX) 使用 [MIT 许可](paperflow/static/katex/LICENSE)。[KaTeX 字体](https://github.com/KaTeX/katex-fonts/blob/master/LICENSE) 版权归 Khan Academy 所有，许可声明一并保留 |

**混元模型适用范围**　[腾讯 HY 社区许可](https://huggingface.co/tencent/HY-MT1.5-7B-GGUF/blob/main/License.txt)规定的授权地域不包括欧盟、英国和韩国，并附带使用和分发条件。请在可适用的范围内使用这些可选模型。基础安装使用 OPUS-MT，可单独选择。

版本和校验值见 [模型清单](scripts/models.json)、[运行依赖](requirements.txt)、[开发依赖](requirements-dev.txt) 和 [安装脚本](scripts/setup.sh)。自带示例由项目中的 [LaTeX 工程](examples/measurements/) 和 [绘图源码](examples/plot.tex) 生成。公开论文只用于本地验证，源码包中不附带公开论文的原文或译文。
