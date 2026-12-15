#!/usr/bin/env bash
# All Python dependencies and optional runtimes are kept under the project root.
set -euo pipefail
cd "$(dirname "$0")/.."
models=()
requirements=requirements.txt
vulkan=0
tinytex=0
with_models=1
for arg in "$@"; do
  case "$arg" in
    --hy|--hy7) models+=("$arg");;
    --dev) requirements=requirements-dev.txt;;
    --vulkan) vulkan=1;;
    --tex) tinytex=1;;
    --no-models) with_models=0;;
    -h|--help) echo './scripts/setup.sh [--dev] [--tex] [--hy] [--hy7] [--vulkan] [--no-models]'; exit 0;;
    *) echo "未知选项 $arg" >&2; exit 1;;
  esac
done
if (( vulkan && ! ${#models[@]} )); then
  echo "--vulkan 需要同时设置 --hy 或 --hy7。" >&2
  exit 1
fi
mkdir -p .cache .tools
export UV_CACHE_DIR="$PWD/.cache/uv"
if command -v uv >/dev/null; then
  if [ ! -x .venv/bin/python ]; then uv venv --python 3.11 .venv; fi
  install=(uv pip install --python .venv/bin/python)
else
  if [ ! -x .venv/bin/python ]; then python3.11 -m venv .venv; fi
  install=(.venv/bin/python -m pip install)
fi
.venv/bin/python -c 'import sys; assert sys.version_info[:2] == (3,11), "请使用 Python 3.11"'
"${install[@]}" -r "$requirements"
if (( ${#models[@]} )); then
  export CMAKE_BUILD_PARALLEL_LEVEL="${CMAKE_BUILD_PARALLEL_LEVEL:-6}"
  export CMAKE_ARGS="-DGGML_NATIVE=ON -DGGML_CUDA=OFF -DGGML_VULKAN=OFF -DLLAMA_CURL=OFF"
  "${install[@]}" 'llama-cpp-python==0.3.38'
  if (( vulkan )); then
    wheel='llama_cpp_python-0.3.38-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl'
    url="https://github.com/abetlen/llama-cpp-python/releases/download/v0.3.38-vulkan/$wheel"
    "${install[@]}" --target .tools/vulkan --no-deps "$url#sha256=0529ca02aa28116b417d54214c2c722405b8d416b8bed14348abe82e203ed899"
  fi
fi
if (( with_models )); then .venv/bin/python scripts/models.py "${models[@]}"; fi
if (( tinytex )); then ./scripts/tinytex.sh; fi
.venv/bin/python -m paperflow doctor
echo "运行 ./start.sh 后在浏览器中打开 http://127.0.0.1:8765/"
