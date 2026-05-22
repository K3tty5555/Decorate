#!/usr/bin/env bash
# DWG 户型图解析器 wrapper
#
# 用法：
#   bash <skill-path>/tools/run-parse-dwg.sh <input.dwg> [output_dir]
#
# 第一次运行时自动 npm install @mlightcad/libredwg-web 到 ~/.cache/zhuangxiu-dwg-parser/
# 之后每次直接调用 parse-dwg.mjs（轻量）

set -e

if [ $# -lt 1 ] || [ "$1" = "-h" ] || [ "$1" = "--help" ]; then
  echo "Usage: bash run-parse-dwg.sh <input.dwg> [output_dir]"
  echo ""
  echo "解析 DWG 户型图，输出 JSON + SVG + HTML"
  echo "默认 output_dir = <input.dwg 所在目录>/<basename>-parsed/"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK_DIR="${HOME}/.cache/zhuangxiu-dwg-parser"

# 检查 node 是否可用
if ! command -v node >/dev/null 2>&1; then
  echo "ERROR: node 没装。请先装 Node.js（建议 18+）" >&2
  exit 2
fi

# 第一次运行时 setup（装 npm 包到工作目录，不污染 skill 目录）
mkdir -p "$WORK_DIR"
cd "$WORK_DIR"

if [ ! -d "node_modules/@mlightcad/libredwg-web" ]; then
  echo "[run-parse-dwg] 第一次运行：安装 @mlightcad/libredwg-web（约 8 秒）..." >&2
  if [ ! -f "package.json" ]; then
    npm init -y > /dev/null 2>&1
  fi
  npm install @mlightcad/libredwg-web 2>&1 | tail -2 >&2
fi

# 同步最新的 parse-dwg.mjs（每次都覆盖，确保用 skill 里的最新版）
cp "$SCRIPT_DIR/parse-dwg.mjs" "$WORK_DIR/parse-dwg.mjs"

# 执行
node "$WORK_DIR/parse-dwg.mjs" "$@"
