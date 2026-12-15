#!/usr/bin/env bash
# Optional project-local TeX Live. The system TeX Live installation works too.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ "$(uname -s)-$(uname -m)" != "Linux-x86_64" ]; then
  echo "此脚本适用于 Linux x86_64，请在其他平台使用系统 TeX Live。" >&2
  exit 1
fi
mkdir -p .cache .tools
archive="$PWD/.cache/TinyTeX.tar.xz"
tex="$PWD/.tools/.TinyTeX"
if [ ! -x "$tex/bin/x86_64-linux/xelatex" ]; then
  if [ ! -f "$archive" ]; then
    curl --proto '=https' --proto-redir '=https' -fSL --retry 3 --max-time 1800 -C - \
      https://github.com/rstudio/tinytex-releases/releases/download/v2026.12.04/TinyTeX-linux-x86_64-v2026.12.04.tar.xz \
      -o "$archive.part"
    mv "$archive.part" "$archive"
  fi
  echo "4623bb08cc7f7e591005d057f926d88b037bc8693222eb577140122a5a6058ea  $archive" | sha256sum -c -
  tar -xJf "$archive" -C .tools
fi
export PATH="$tex/bin/x86_64-linux:$PATH"
export HOME="$PWD/.cache"
repo="${PAPERFLOW_CTAN:-https://mirrors.tuna.tsinghua.edu.cn/CTAN/systems/texlive/tlnet}"
tlmgr --repository "$repo" install xecjk ctex fandol tex-gyre subfiles algorithm2e environ import titlesec enumitem \
  ieeeconf ieeetran elsarticle latexmk xstring newtx sttools dblfloatfix abstract preprint siunitx \
  mathtools adjustbox placeins xifthen seqsplit standalone physics newunicodechar bbm bbm-macros \
  soul ulem wrapfig makecell titling appendix comment biber biblatex tocloft tcolorbox \
  fontawesome5 hyphenat multirow cleveref needspace
for file in xeCJK.sty FandolSong-Regular.otf texgyretermes-regular.otf adjustbox.sty amsmath.sty; do
  kpsewhich "$file"
done
