#!/usr/bin/env bash
# 启动 WebView 界面（React + Arco）。Tk 版 run.sh 仍然可用，两个界面并存。
cd "$(dirname "$0")"

# ---- 选解释器 ----------------------------------------------------------
# 优先用仓库里的 .venv：依赖装在那里，且浏览器内核版本与之一致。
# 用系统 python3 时，若它装的 playwright 版本与缓存里的内核不匹配，
# 会报 "Executable doesn't exist"——而这台机器的共享缓存目录属 root，
# 普通用户补装不了（2026-12 实测）。
PY=""
if [ -x ".venv/bin/python" ]; then
    PY=".venv/bin/python"
elif command -v python3 &>/dev/null; then
    PY="python3"
else
    echo "[!] Python3 not found. Please install Python 3.10+"
    exit 1
fi

if ! "$PY" -c "import sys; exit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
    echo "[!] Python 3.10+ is required. Current version:"
    "$PY" --version
    echo "    macOS 上可先建虚拟环境："
    echo "    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pywebview"
    exit 1
fi

# ---- 依赖 --------------------------------------------------------------
if ! "$PY" -c "import playwright" &>/dev/null; then
    echo "[*] Installing dependencies..."
    "$PY" -m pip install -r requirements.txt || { echo "[!] pip install failed"; exit 1; }
fi

if ! "$PY" -c "import webview" &>/dev/null; then
    echo "[*] Installing pywebview..."
    "$PY" -m pip install pywebview || { echo "[!] pywebview install failed"; exit 1; }
fi

# ---- 浏览器内核 --------------------------------------------------------
# 优先用项目内的 .playwright-browsers。共享缓存 ~/Library/Caches/ms-playwright
# 若属 root（装过一次别的版本后很常见），当前用户既装不了新内核也删不掉旧的，
# 于是 playwright 会一直报 "Executable doesn't exist" 且无法自愈。
# 指到项目内就不用 sudo，也不受别的项目影响。
if [ -d ".playwright-browsers" ]; then
    export PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers"
fi

# 幂等：已装好则秒退；缺内核时自动下载（下载到上面那个目录）
if ! "$PY" -c "
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    p.chromium.launch(headless=True).close()
" &>/dev/null; then
    echo "[*] Installing browser engine..."
    "$PY" -m playwright install chromium || { echo "[!] Browser engine install failed"; exit 1; }
fi

"$PY" fanqie_web.py "$@"
