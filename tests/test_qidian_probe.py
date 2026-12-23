# -*- coding: utf-8 -*-
"""Phase 0 起点客户端探测与 qidian probe 子命令测试（零依赖）。"""
import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FAILED = []


def check(label, cond, detail=""):
    print(("  [PASS] " if cond else "  [FAIL] ") + label + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        FAILED.append(label)


from platforms.qidian.probe import (  # noqa: E402
    find_qidian_app_candidates,
    format_probe_report,
    probe_qidian_desktop,
)


class FakeSpawnedProc:
    def __init__(self):
        self.alive = True
        self.terminated = 0
        self.killed = 0

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.terminated += 1
        self.alive = False

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed += 1
        self.alive = False


async def run_all():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        app_bundle = tmp_dir / "作家助手.app" / "Contents" / "MacOS"
        app_bundle.mkdir(parents=True)
        exe = app_bundle / "作家助手"
        exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

        print("== 测试 1：macOS .app 路径扫描与可执行文件解析 ==")
        cands_scan = find_qidian_app_candidates(platform="darwin", search_roots=[tmp_dir])
        check("扫描目录命中 作家助手.app 可执行文件", cands_scan == [exe], str(cands_scan))

        cands_custom = find_qidian_app_candidates(
            platform="darwin", custom_path=str(tmp_dir / "作家助手.app")
        )
        check("传入 .app 目录自动解析 Contents/MacOS 可执行文件", cands_custom == [exe])

        print("== 测试 2：未找到客户端时推荐降级 web ==")
        empty_dir = tmp_dir / "empty_apps"
        empty_dir.mkdir()
        r_missing = await probe_qidian_desktop(
            port=19223,
            timeout_s=0.3,
            platform="darwin",
            search_roots=[empty_dir],
            fetch_json=lambda url, timeout=1.0: None,
        )
        check("未找到客户端 cdp_ok is False", r_missing["cdp_ok"] is False)
        check("未找到客户端 recommended_driver == web", r_missing["recommended_driver"] == "web")
        check("报告可读且提及 write.qq.com", "write.qq.com" in format_probe_report(r_missing))

        print("== 测试 3：找到客户端但 CDP 端口无响应时降级 web 并清理进程 ==")
        spawned_fail = []

        def fake_popen_fail(cmd, **kw):
            p = FakeSpawnedProc()
            spawned_fail.append((cmd, p))
            return p

        r_blocked = await probe_qidian_desktop(
            port=19224,
            timeout_s=0.25,
            platform="darwin",
            search_roots=[tmp_dir],
            popen_fn=fake_popen_fail,
            fetch_json=lambda url, timeout=1.0: None,
        )
        check("CDP 无响应时 cdp_ok is False", r_blocked["cdp_ok"] is False)
        check("CDP 无响应时 recommended_driver == web", r_blocked["recommended_driver"] == "web")
        check("启动参数带 --remote-debugging-port=19224",
              len(spawned_fail) == 1 and "--remote-debugging-port=19224" in spawned_fail[0][0])
        check("探测结束已清理拉起的临时客户端进程", spawned_fail[0][1].terminated == 1)

        print("== 测试 4：CDP 端口响应成功时锁定 electron ==")
        spawned_ok = []

        def fake_popen_ok(cmd, **kw):
            p = FakeSpawnedProc()
            spawned_ok.append((cmd, p))
            return p

        def fake_fetch_ok(url, timeout=1.0):
            if url.endswith("/json/version"):
                return {"Browser": "Chrome/124.0.0.0", "webSocketDebuggerUrl": "ws://127.0.0.1:19225/devtools/browser/abc"}
            if url.endswith("/json/list"):
                return [{"id": "1", "type": "page", "title": "作家助手", "url": "file:///app/index.html"}]
            return None

        r_ok = await probe_qidian_desktop(
            port=19225,
            timeout_s=0.5,
            platform="darwin",
            search_roots=[tmp_dir],
            popen_fn=fake_popen_ok,
            fetch_json=fake_fetch_ok,
        )
        check("CDP 可用时 cdp_ok is True", r_ok["cdp_ok"] is True)
        check("CDP 可用时 recommended_driver == electron", r_ok["recommended_driver"] == "electron")
        check("记录 Browser 版本", r_ok["cdp_version"].get("Browser") == "Chrome/124.0.0.0")
        check("记录页面目标标题", len(r_ok["targets"]) == 1 and r_ok["targets"][0]["title"] == "作家助手")
        check("报告中包含桌面端接管结论", "electron" in format_probe_report(r_ok).lower() or "桌面端" in format_probe_report(r_ok))


asyncio.run(run_all())

print("== 测试 5：CLI 子命令 qidian / qidian probe -h 可解析 ==")
r_q = subprocess.run(
    [sys.executable, str(ROOT / "fanqie_upload.py"), "qidian", "-h"],
    capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT),
)
check("qidian -h 返回 0", r_q.returncode == 0, r_q.stderr)

r_p = subprocess.run(
    [sys.executable, str(ROOT / "fanqie_upload.py"), "qidian", "probe", "-h"],
    capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT),
)
check("qidian probe -h 返回 0 且含 --app-path 和 --port",
      r_p.returncode == 0 and "--app-path" in r_p.stdout and "--port" in r_p.stdout,
      r_p.stderr)

if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("全部通过")
