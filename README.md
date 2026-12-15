# PaperFlow · 论文翻译与重排

在本机把英文论文译成简体中文，查看原文与译文，校正公式，下载可继续编辑的 LaTeX 工程。**有源码时首选 LaTeX 模式**，它能沿用作者的排版，并完整保留数学源码。只有 PDF 时可以重新识别版面，按阅读顺序排成单栏。

## 立即试用

首次克隆或下载源码后，请先按[在新机器安装](#在新机器安装)准备运行环境。仓库包含示例论文，模型权重和 TeX 环境由安装脚本单独下载。配置好环境后，在项目根目录运行以下命令启动服务。

```bash
./start.sh
```

打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)，选择一个标签，点右上角的 **试用示例** 或下方的示例文档。如需换端口可运行 `./start.sh --port 8766`。首次加载模型需要一些时间。终端中按 Ctrl+C 可停止服务。

| 想做什么 | 入口 | 操作 |
| --- | --- | --- |
| 翻译论文并沿用原模板 | LaTeX 源码 | 输入 arXiv 编号或链接，上传 `.tex`、`.zip`、`.tar.gz`，也能直接粘贴源码 |
| 使用自己的模型 | 翻译模型 → 配置 API | 输入服务地址和密钥，获取模型或手填模型 ID，测试后保存 |
| 给已有论文换一个模型 | 阅读器 → 换模型 | 选好模型后点「新建译文」。使用同一份原始文件，保留旧译文和已有校对 |
| 阅读或翻译只有 PDF 的论文 | PDF 重排 | 上传 PDF 或输入 arXiv 编号，可选页码 `1-4,7`。只做重排时选择「保留原文」 |
| 从截图获取公式源码 | 公式识别 | 上传或粘贴一张 PNG、JPEG、WebP 图片。也能在文档的原文 PDF 上点「框选公式」 |

多文件项目请将主文件、子文件、图片、样式和参考文献一起打包。主文件识别有误时，在「术语表与高级设置」里填入相对于压缩包根目录的路径，例如 `paper/main.tex`。手工粘贴的正文片段会自动套用基础模板。

![PaperFlow 原文与译文联动定位](docs/comparison.png)

## 怎么校对

- 在「原译对照」或「原文对照」中点击段落，另一侧会跳到对应位置。遇到分页差异可关闭联动，或者切到「看段落」逐段核对。位置由 SyncTeX 和页面文字估算，跨栏段落和浮动图表可能略有偏移。
- 在「流式阅读」中切换原文、译文、双语，调字号、行距和主题。左侧目录能跳到章节、公式、图表和待核对段落。可解析的 LaTeX 交叉引用支持点击跳转。
- 在流式阅读和单文件离线阅读页，常见的 `tabular`、`tabularx`、`longtable` 表格可选中复制。支持合并行列、数学公式、引用、`\resizebox` 嵌套表格和通过 `\input` 引入的数据行。宽表可左右滑动，点「放大表格」或「查看原图」核对细节。复杂自定义命令优先显示编译截图。
- 图片按原始比例显示，参考源码指定的尺寸和 PDF 版面宽度。点插图即可放大，使用加减号缩放，按 Esc 关闭。原模板 PDF 继续采用作者的布局。
- 点击「校对」修改一段译文。`⟦0⟧`、`⟦1⟧` 等标记代表公式、引用、排版命令或空格。请保留全部标记和相对顺序。保存会重新编译并更新下载项。
- 点击公式查看并复制 LaTeX。源码模式锁定原数学表达式，需要改动时下载工程。PDF 或图片识别的公式可以对照原图修改，输入公式主体即可，无需添加 `$`。浏览器使用 KaTeX 预览，最终排版以 XeLaTeX 为准。
- 公式识别可能混淆负号、上下标、希腊字母和相似字符。低置信度会有提示，不能可靠排版的公式尽量保留原图。即使没有告警，也请核对关键数值、结论和符号。
- 术语表为 UTF-8 文本，每行填写 `英文术语 = 中文译法`，支持空行和 `#` 注释，最多 500 条。可参考 [示例术语表](examples/glossary.txt)。

## 导出结果

选择阅读器右上角的「下载」。可用文件取决于输入类型和编译结果。

| 文件 | 用途 |
| --- | --- |
| `translated.pdf` | 按原模板排版的译文、单栏重排结果，或紧凑裁切的公式 PDF |
| `original.pdf` | 源码编译得到的原文，或上传的原 PDF。只选部分页时，原 PDF 仍包含完整输入 |
| `bilingual.pdf` | 左右对照的 PDF，根据段落位置匹配页码。译文长短不同时，同一原页可能出现多次 |
| `project.zip` | 保留子文件及资源的译后工程，或重排生成的 `main.tex` 和图片。解压后用 XeLaTeX 编译 |
| `reader.html` | 内嵌图表、公式渲染器和字体的单文件离线双语阅读页 |
| `markdown.zip` | `original.md`、`paper.md` 与图片资源。复杂的自定义数学宏可能需要原 TeX 定义 |
| `paper.tex`、`paper.md` | 单独的主文件或正文，包含外部资源时请优先下载相应压缩包 |
| `formula.png` | 单个公式重新排版后导出的高分辨率图片 |
| `document.json`、`compile.log`、`original.log` | 段落、翻译、公式、坐标、核对提示与编译诊断 |

## 命令行

在根目录执行，`-o` 指向一个尚不存在或空的目录。下面的示例可以独立运行。arXiv 输入需要联网。

```bash
.venv/bin/python -m paperflow doctor
.venv/bin/python -m paperflow translate examples/measurements.zip -o output/source-demo
.venv/bin/python -m paperflow verify examples/measurements.zip output/source-demo
.venv/bin/python -m paperflow translate examples/measurements --main main.tex \
  --glossary examples/glossary.txt -o output/project-demo
.venv/bin/python -m paperflow translate 1706.03762 --engine hy7 -o output/attention
.venv/bin/python -m paperflow translate examples/measurements.pdf --pages 1 -o output/pdf-demo
.venv/bin/python -m paperflow translate examples/measurements.pdf --engine none --ocr -o output/scan-demo
.venv/bin/python -m paperflow translate examples/equation.png -o output/formula-demo
```

- `--mode auto|latex|pdf|formula` 默认按输入判断。arXiv 默认取源码，`--mode pdf` 直接获取 PDF。
- `--engine auto|hy7|hy|local|api|none` 选择翻译模型。`auto` 只在本地引擎里按 7B、1.8B、OPUS-MT 的顺序选择。`none` 保留原文。
- `--ocr` 强制对 PDF 文字做 OCR，适合存在乱码文字层的英文扫描件。普通 PDF 建议让程序自动判断。
- `--no-compile` 跳过编译，仍生成工程、离线阅读页和结构化结果。返回码 0 表示完成，1 表示输入或任务失败，2 表示请求了编译且未能生成排版 PDF。

### 核对译后工程

`verify` 独立解析两个本地 LaTeX 工程，无需运行模型或 TeX。第一个参数是原源码文件、压缩包或目录，第二个可以是输出目录、下载的 `project.zip` 或解压后的工程。可用 `--main` 指定主文件。

它按出现顺序比对能解析到的公式、表格、引用、插图命令、网址和行内代码，另用 SHA-256 比对图片、样式等资源。若模板副本中加入了针对 pdfTeX 的兼容条件，会逐字节核实并单独列出适配数量。发现差异会返回非零退出码，并尽可能给出原文位置。这个检查不衡量译文语义，不验证所有自定义宏，也不适用于从 PDF 识别出的近似公式。


## 在新机器安装

本版面向 **Linux x86_64 和 Python 3.11**。使用 [uv](https://docs.astral.sh/uv/) 或已装好 `venv` 的 `python3.11`。下面列出 Debian / Ubuntu 上常用的系统依赖。编译依赖 Bubblewrap、可用的非特权用户命名空间和 `/usr/bin/prlimit`。宿主机策略不允许运行 Bubblewrap 时仍可导出源码和 HTML。

```bash
sudo apt-get install bubblewrap util-linux curl xz-utils ca-certificates \
  libgl1 libglib2.0-0 libgomp1 libfontconfig1 build-essential cmake
```

基础安装可在 CPU 上运行。安装脚本会在项目内建立 `.venv`，下载约 362 MB 的 OPUS-MT、版面、文字及公式识别模型，并检查 SHA-256。`--tex` 将 TinyTeX、中文字体及常用宏包装在 `.tools/.TinyTeX`。若使用系统 TeX Live，可省略 `--tex`，需要 XeLaTeX、xdvipdfmx、xeCJK、Fandol、TeX Gyre、amsmath、adjustbox、standalone 等，参见 [宏包列表](scripts/tinytex.sh)。

```bash
./scripts/setup.sh --tex
./start.sh
```

更高质量的英译中可选装混元翻译。安装前请阅读[第三方组件及模型许可说明](THIRD_PARTY.md)。`--hy` 对应 1.8B，增加约 1.13 GB，`--hy7` 对应 7B，增加约 4.62 GB。两个参数可以分别使用。`--vulkan` 额外安装 Linux Vulkan 运行库，项目内自动选择逻辑目前面向已安装 Vulkan 驱动且存在 `/dev/nvidia0` 的 NVIDIA 设备。CPU 上请省略该参数。以下命令安装本次开发测试使用的完整配置。

```bash
./scripts/setup.sh --dev --tex --hy --hy7 --vulkan
.venv/bin/python scripts/models.py --verify --hy --hy7
.venv/bin/python -m paperflow doctor
./start.sh
```

- 权重地址、版本和校验值在 [scripts/models.json](scripts/models.json)。首次安装要能访问 Python 包索引、Hugging Face、GitHub 和 CTAN。中途断线可重跑安装命令。
- `PAPERFLOW_MODELS` 指定模型目录，`PAPERFLOW_HOME` 指定本地任务目录。两者都应指向可读写的本机路径。`PAPERFLOW_CTAN` 可覆盖 TeX Live 镜像。
- 如显卡内存不足或驱动不兼容，可用 `PAPERFLOW_DEVICE=cpu ./start.sh` 并选择较小的本地模型。CPU 上 7B 处理整篇论文会比较慢。

### 配置翻译 API

1. 在工作台点「翻译模型」旁的 **配置 API**。阅读器中也可点「换模型 → 配置 API」。
2. 填写兼容 OpenAI Chat Completions 的 **Base URL**。例如 `https://api.example.com/v1` 或 `http://127.0.0.1:11434/v1`。也可粘贴完整的 `/v1/chat/completions` 地址。只填域名和端口会补上 `/v1`，其他自定义路径保持原样。
3. 在 **API Key** 内填密钥。无需鉴权的本机服务可留空。点击「获取模型」会向该地址的 `/models` 接口请求列表。选一个支持聊天补全的模型，也可手填服务商提供的模型 ID。列表不可用时仍能手填。
4. 「测试连接」只发送一句测试指令，可能产生少量 API 费用。点「保存并选用」后可在工作台的模型下拉框切换。保存配置不会触发对论文的翻译。刷新页面后优先选择本地模型。
5. 选择 API 翻译后，服务会收到待译文字片段、相关术语和翻译指令。原始文件、图片和 OCR 过程留在本机。排队任务沿用提交时选择的模型，执行前若服务地址发生变化会停止。只处理保密材料时可选择本地模型。

网页保存的配置优先于环境变量。密钥以明文写入本机 `.paperflow/api.json`（权限 `0600`），请勿分享该文件。密钥不会回填到浏览器，也不会写入任务、导出文件或浏览器存储。使用同一地址时可留空沿用现有密钥，更换地址后需重新填写。用「清除配置」删除本机文件并恢复环境变量。远程服务建议使用 HTTPS。

命令行同样读取上述配置。也可在启动前设置 `PAPERFLOW_API_BASE`、`PAPERFLOW_API_MODEL` 和可选的 `PAPERFLOW_API_KEY`。用 `--engine api` 显式选用服务，`--api-model 模型ID` 可以只为当前任务更换模型。未配置服务时本地模型和仅重排功能可照常使用。

## 处理方式和已知边界

1. **源码**。按入口递归查找常用的 `\input`、`\include`、`\subfile` 和 `\import`。只对标题、摘要、正文、图表题注、脚注等可替换范围做翻译。公式、交叉引用、URL 和排版命令作为受保护标记，写回时恢复原字符。作者、参考文献列表、表格单元格、图内文字、代码和复杂自定义命令通常保留原文。
2. **翻译**。模型输出会经过标记顺序、数字和百分数校验，失败会细分重试，仍失败时保留对应原文并提示。翻译时会整体保护 15--35 这样的 LaTeX 数值区间，让模型读到完整的百分数，并在写回时恢复原有的百分号转义。校验无法判断所有语义、单位和推理是否正确。对术语特别敏感的稿件建议先提供术语表。
3. **PDF**。使用 DocLayout-YOLO 区分段落、标题、图表等区域，优先利用 PDF 文字层，对英文扫描页启用 OCR。按照栏和跨栏结构排序，合并连续文本。图表保留原图，图注可翻译。部分原生表格的字符能与原页对应时，还可查看识别数据。单元格边界仍可能有误，请对照原图。密集脚注、复杂多栏、旋转页面和跨页表格可能产生错序或漏识别。每次最多处理 150 页。
4. **公式**。Pix2Text 的检测和识别模型处理行内和独立公式，PDF 中能提取的编号会在重排中保留。简单数字有时会被当作普通文本。复杂矩阵、多行推导和手写符号需要重点检查，必要时重新框选。源码内原有的数学环境直接保留，不走 OCR。
5. **编译**。在隔离副本中运行 XeLaTeX，必要时补跑 BibTeX 或 Biber，再用 xdvipdfmx 生成 PDF。兼容部分 pdfTeX 指令，按需插入中文字体，尽可能维持原模板。仅支持 pdfLaTeX / LuaLaTeX、依赖外部命令、缺少样式文件或字体的工程可能无法直接生成 PDF。可先下载工程和日志，检查首个报错。页面上的「原文 PDF」在源码模式来自重新编译，可能与出版社 PDF 不同。

## 数据和使用范围

本机网页仅监听 `127.0.0.1`，没有多用户账号和访问控制，不适合直接公开到互联网。上传的文件、提取的内容、任务进度和结果保存在 `.paperflow/jobs/`。在文库删除任务会删除其本机副本与结果，保留自己电脑上的原文件和已另存的下载件。命令行处理使用临时目录和指定输出目录。请求 arXiv 时只按编号请求指定站点的公开文件。

单个上传文件最多 100 MB，源码工程至多 4000 个文件、解压后 300 MB，每个 TeX 文件至多 8 MB。只导入常用文档资源，忽略隐藏项及不支持的类型。请使用仅包含论文所需资源的独立目录，下载工程前检查其中是否含有不应共享的附件。TeX 在无网络、禁止 shell escape 的隔离环境编译。不要在未检查来源的情况下对陌生工程解除隔离。

## 开发与验证

```bash
.venv/bin/ruff check paperflow tests scripts
.venv/bin/python -m pytest -q
PAPERFLOW_INTEGRATION=1 .venv/bin/python -m pytest -q
.venv/bin/python tests/browser_smoke.py --engine hy7 --screenshots tmp/ui
.venv/bin/python tests/browser_models.py --screenshots tmp/ui
```

`--dev` 安装测试依赖。默认单元测试不需要联网或模型。集成测试会运行实际 OCR、本地翻译、Bubblewrap 编译和临时任务接口。浏览器测试使用独立临时文库，优先调用 Google Chrome / Chromium，也可设置 `CHROME_PATH`。未安装 7B 时，测试可以改用 `--engine local`。

[示例工程](examples/measurements/) 含两栏正文、分文件、数学宏、交叉引用和矢量图。[实际测试记录](docs/verification.md) 给出了源码往返核对、扫描页测试和识别限制。
