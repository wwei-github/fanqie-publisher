#!/usr/bin/env bash
# 启动 WebView 界面（React + Arco）。Tk 版 run.sh 仍然可用，两个界面并存。
cd "$(dirname "$0")"

if ! command -v python3 &>/dev/null; then
    echo "[!] Python3 not found. Please install Python 3.10+"
    exit 1
fi

if ! python3 -c "import sys; exit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
    echo "[!] Python 3.10+ is required. Current version:"
    python3 --version
    exit 1
fi

if ! python3 -c "import playwright" &>/dev/null; then
    echo "[*] Installing dependencies..."
    python3 -m pip install -r requirements.txt || { echo "[!] pip install failed"; exit 1; }
fi

if ! python3 -c "import webview" &>/dev/null; then
    echo "[*] Installing pywebview..."
    python3 -m pip install pywebview || { echo "[!] pywebview install failed"; exit 1; }
fi

# 幂等：浏览器版本已对则秒退，不对/缺失则自动下载
python3 -m playwright install chromium || { echo "[!] Browser engine install failed"; exit 1; }

python3 fanqie_web.py "$@"
