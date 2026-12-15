#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "请先在项目根目录执行 ./scripts/setup.sh" >&2
  exit 1
fi
exec .venv/bin/python -m paperflow serve "$@"
