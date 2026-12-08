#!/usr/bin/env python3
"""番茄作家批量上传工具 · WebView 界面启动入口。

把 Tkinter 界面换成由系统 WebView 渲染的 React 页面（macOS WKWebView /
Windows WebView2 / Linux WebKitGTK），引擎仍是 ``fanqie_upload``，一行不改。
Tk 版 ``fanqie_gui.py`` 保留可用，两个入口并存、可随时回退。

为什么不用 Electron：那要额外打包一整套 Chromium（上百 MB）。pywebview
直接用系统自带的 WebView，只多一个 pip 依赖。

用法:
    python fanqie_web.py                # 启动界面
    python fanqie_web.py --dev          # 指向 Vite dev server（前端热更新）
    python fanqie_web.py --debug        # 打开 WebView 的开发者工具
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"

# 前端构建产物。相对路径交给 pywebview 会自动起内置 HTTP 服务器，
# 于是 ES 模块 / fetch 都正常（绝对路径走 file://，会被 CORS 限制）。
DIST_INDEX = WEB / "dist" / "index.html"
DEV_URL = "http://localhost:5173"


def _check_webview() -> bool:
    try:
        import importlib
        importlib.import_module("webview")
        return True
    except ImportError:
        print("[!] 缺少 pywebview。请先安装：")
        print("    pip install pywebview")
        if sys.platform == "linux":
            print("    # Linux 还需选一个后端：")
            print("    pip install 'pywebview[gtk]'   或   pip install 'pywebview[qt]'")
        return False


def _check_dist() -> bool:
    if DIST_INDEX.exists():
        return True
    print("[!] 前端尚未构建，找不到 web/dist/index.html")
    print("    开发者在 web/ 目录下执行：")
    print("      npm install && npm run build")
    print("    或用开发模式（需要先 npm run dev）：")
    print("      python fanqie_web.py --dev")
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="番茄作家批量上传工具（WebView 界面）")
    parser.add_argument("--dev", action="store_true",
                        help="连接 Vite 开发服务器（前端热更新）")
    parser.add_argument("--debug", action="store_true",
                        help="打开 WebView 开发者工具")
    parser.add_argument("--url", default="",
                        help="自定义页面地址（覆盖默认）")
    args = parser.parse_args()

    if not _check_webview():
        return 1

    if args.dev:
        url = DEV_URL
    elif args.url:
        url = args.url
    else:
        if not _check_dist():
            return 1
        # 必须给**绝对**路径：相对路径在 pywebview 里依赖进程 cwd，从别的
        # 目录启动（如桌面快捷方式 / 定时任务）就会白屏——实测相对路径时
        # 页面根本没加载，evaluate 拿到的是空白。绝对路径同样会被 pywebview
        # 起内置 HTTP 服务器托管（不是 file://），ES 模块与 fetch 都正常。
        url = str(DIST_INDEX)

    import webview  # 延迟导入，便于 --help 在无 pywebview 时也能用

    # 延迟导入 bridge：它会 import fanqie_upload（连带 playwright）。
    # 放在这里是为了让 argparse --help 不受这些依赖影响。
    sys.path.insert(0, str(WEB / "bridge"))
    from api import Api  # noqa: E402

    api = Api()
    window = webview.create_window(
        "番茄作家 · 连载发布工作台",
        url=url,
        js_api=api,
        width=1180,
        height=860,
        min_size=(960, 640),
        confirm_close=True,
    )
    api.attach_window(window)

    # 关闭时若有任务在跑，要让人知道会被中断（与 Tk 版同一条约定）。
    def _on_closing():
        status = api.job_status()
        if status.get("running"):
            return window.create_confirmation_dialog(
                "还有任务在跑", "现在关闭会中断当前任务，确定要退出吗？")
        return True

    window.events.closing += _on_closing

    webview.start(debug=args.debug)
    return 0


if __name__ == "__main__":
    sys.exit(main())
