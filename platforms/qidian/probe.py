# -*- coding: utf-8 -*-
"""Phase 0 起点客户端实机探测：定位桌面端并检验 --remote-debugging-port 可用性。"""

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

_APP_KEYWORDS = ("作家助手", "起点作家", "qidian", "yuewen", "writer")


def _resolve_macos_bundle_exe(app_dir: Path) -> Path | None:
    """从 .app 包目录解析 Contents/MacOS 下的主可执行文件。"""
    macos_dir = app_dir / "Contents" / "MacOS"
    if not macos_dir.is_dir():
        return None
    try:
        entries = sorted(p for p in macos_dir.iterdir() if p.is_file())
    except OSError:
        return None
    if not entries:
        return None
    stem = app_dir.stem
    for p in entries:
        if p.name == stem:
            return p
    return entries[0]


def find_qidian_app_candidates(
    platform: str | None = None,
    custom_path: str = "",
    search_roots: list[Path] | None = None,
) -> list[Path]:
    """扫描本机可能的起点「作家助手」桌面端可执行路径。"""
    plat = platform or sys.platform
    candidates: list[Path] = []

    if custom_path:
        cp = Path(custom_path).expanduser()
        try:
            exists = cp.exists()
        except OSError:
            return candidates
        if exists:
            if plat == "darwin" and cp.is_dir() and cp.suffix == ".app":
                exe = _resolve_macos_bundle_exe(cp)
                if exe is not None:
                    candidates.append(exe)
            elif cp.is_file():
                candidates.append(cp)
        return candidates

    if plat == "darwin":
        roots = search_roots if search_roots is not None else [
            Path("/Applications"),
            Path.home() / "Applications",
        ]
        for root in roots:
            try:
                is_dir = root.is_dir()
                children = sorted(root.iterdir()) if is_dir else []
            except OSError:
                continue
            for item in children:
                try:
                    if item.suffix.lower() != ".app" or not item.is_dir():
                        continue
                except OSError:
                    continue
                low = item.name.lower()
                if any(kw in low for kw in _APP_KEYWORDS):
                    exe = _resolve_macos_bundle_exe(item)
                    if exe is not None:
                        candidates.append(exe)
        return candidates

    if plat == "win32":
        env_dirs = [
            os.environ.get("LOCALAPPDATA", ""),
            os.environ.get("PROGRAMFILES", ""),
            os.environ.get("PROGRAMFILES(X86)", ""),
        ]
        rel_paths = (
            Path("Programs") / "作家助手" / "作家助手.exe",
            Path("作家助手") / "作家助手.exe",
            Path("Programs") / "QidianWriter" / "作家助手.exe",
        )
        for base in env_dirs:
            if not base:
                continue
            for rel in rel_paths:
                p = Path(base) / rel
                if p.is_file() and p not in candidates:
                    candidates.append(p)
        return candidates

    return candidates


def _default_fetch_json(url: str, timeout: float = 1.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            return json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError):
        return None


async def probe_cdp_port(
    port: int,
    timeout_s: float = 8.0,
    fetch_json=None,
) -> dict:
    """轮询检测本地 Chrome DevTools Protocol 端口是否已就绪。"""
    fetcher = fetch_json or _default_fetch_json
    ver_url = f"http://127.0.0.1:{int(port)}/json/version"
    list_url = f"http://127.0.0.1:{int(port)}/json/list"

    deadline = time.monotonic() + max(0.05, float(timeout_s))
    last_err = "CDP 端口未响应"
    while True:
        ver = fetcher(ver_url, timeout=0.8)
        if isinstance(ver, dict) and (ver.get("webSocketDebuggerUrl") or ver.get("Browser")):
            targets = fetcher(list_url, timeout=0.8)
            return {
                "ok": True,
                "version": ver,
                "targets": targets if isinstance(targets, list) else [],
                "error": "",
            }
        if time.monotonic() >= deadline:
            break
        await asyncio.sleep(0.1)

    return {"ok": False, "version": {}, "targets": [], "error": last_err}


def _stop_proc_quietly(proc) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
    except Exception:
        pass


async def probe_qidian_desktop(
    app_path: str = "",
    port: int = 9223,
    timeout_s: float = 10.0,
    keep_open: bool = False,
    platform: str | None = None,
    popen_fn=None,
    fetch_json=None,
    search_roots: list[Path] | None = None,
) -> dict:
    """探测本机「作家助手」桌面端及 CDP 可控性，给出推荐驱动结论。"""
    plat = platform or sys.platform
    candidates = find_qidian_app_candidates(
        platform=plat, custom_path=app_path, search_roots=search_roots
    )
    report = {
        "platform": plat,
        "port": int(port),
        "candidates": [str(p) for p in candidates],
        "launched_app": "",
        "already_listening": False,
        "cdp_ok": False,
        "cdp_version": {},
        "targets": [],
        "recommended_driver": "web",
        "reason": "",
    }

    # 先快速探一下端口是否已有开启中的 CDP 实例
    pre = await probe_cdp_port(port, timeout_s=0.2, fetch_json=fetch_json)
    if pre["ok"]:
        report["already_listening"] = True
        report["cdp_ok"] = True
        report["cdp_version"] = pre["version"]
        report["targets"] = pre["targets"]
        report["recommended_driver"] = "electron"
        report["reason"] = "检测到活跃的 CDP 调试端口，可直接接管桌面客户端"
        return report

    if not candidates:
        report["reason"] = (
            "未在本机找到起点「作家助手」桌面客户端，将使用网页版 write.qq.com 兜底驱动"
        )
        return report

    binary = candidates[0]
    report["launched_app"] = str(binary)
    launcher = popen_fn or subprocess.Popen

    proc = None
    with tempfile.TemporaryDirectory(prefix="qidian_probe_") as tmp_profile:
        cmd = [
            str(binary),
            f"--remote-debugging-port={int(port)}",
            f"--user-data-dir={tmp_profile}",
        ]
        try:
            proc = launcher(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            res = await probe_cdp_port(port, timeout_s=timeout_s, fetch_json=fetch_json)
            if res["ok"]:
                report["cdp_ok"] = True
                report["cdp_version"] = res["version"]
                report["targets"] = res["targets"]
                report["recommended_driver"] = "electron"
                report["reason"] = "桌面客户端支持 --remote-debugging-port，可用 electron 驱动后台接管"
            else:
                report["reason"] = (
                    "已找到桌面客户端，但调试端口未响应（可能被 Electron Fuses 禁用或被已有实例接管），"
                    "将使用网页版 write.qq.com 兜底驱动"
                )
        except OSError as e:
            report["reason"] = (
                f"尝试拉起桌面客户端失败 ({e})，将使用网页版 write.qq.com 兜底驱动"
            )
        finally:
            if not keep_open:
                _stop_proc_quietly(proc)

    return report


def format_probe_report(report: dict) -> str:
    """将探测结果格式化为可读中文诊断报告。"""
    lines = ["=== 起点「作家助手」Phase 0 客户端探测报告 ==="]
    cands = report.get("candidates") or []
    if cands:
        lines.append("发现客户端候选:")
        for c in cands:
            lines.append(f"  - {c}")
    else:
        lines.append("发现客户端候选: （无）")

    lines.append(f"探测端口: 127.0.0.1:{report.get('port')}")
    lines.append(f"CDP 可用: {'是' if report.get('cdp_ok') else '否'}")
    lines.append(f"推荐驱动: {report.get('recommended_driver')}")
    lines.append(f"诊断结论: {report.get('reason')}")

    ver = report.get("cdp_version") or {}
    if ver:
        lines.append(f"内核版本: {ver.get('Browser', '未知')}")
    targets = report.get("targets") or []
    if targets:
        lines.append(f"页面目标 ({len(targets)} 个):")
        for t in targets[:8]:
            title = t.get("title") or "(无标题)"
            url = t.get("url") or ""
            lines.append(f"  * [{t.get('type', '?')}] {title} -> {url}")
    return "\n".join(lines)


async def cmd_probe(args) -> int:
    """CLI 子命令 `qidian probe` 入口。"""
    app_path = getattr(args, "app_path", "") or ""
    port = getattr(args, "port", 9223) or 9223
    timeout = getattr(args, "timeout", 10.0) or 10.0
    keep_open = bool(getattr(args, "keep_open", False))
    report = await probe_qidian_desktop(
        app_path=app_path,
        port=port,
        timeout_s=timeout,
        keep_open=keep_open,
    )
    print(format_probe_report(report))
    return 0
