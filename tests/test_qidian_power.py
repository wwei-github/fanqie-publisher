# -*- coding: utf-8 -*-
"""跨平台防休眠管理器测试（零依赖，注入 fake 系统句柄）。"""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FAILED = []


def check(label, cond, detail=""):
    print(("  [PASS] " if cond else "  [FAIL] ") + label + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        FAILED.append(label)


from platforms.qidian.power import (  # noqa: E402
    ES_CONTINUOUS,
    ES_SYSTEM_REQUIRED,
    SleepInhibitor,
)


class FakeProc:
    def __init__(self, alive=True, wait_timeout=False):
        self.alive = alive
        self.wait_timeout = wait_timeout
        self.terminated = 0
        self.killed = 0

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.terminated += 1
        if not self.wait_timeout:
            self.alive = False

    def wait(self, timeout=None):
        if self.wait_timeout and self.alive:
            raise TimeoutError("simulated wait timeout")
        return 0

    def kill(self):
        self.killed += 1
        self.alive = False


print("== macOS caffeinate 正常启停与异常安全释放 ==")
calls = []
procs = []


def fake_popen(cmd, **kwargs):
    calls.append((cmd, kwargs))
    p = FakeProc()
    procs.append(p)
    return p


inh = SleepInhibitor(enabled=True, platform="darwin", popen_fn=fake_popen, pid=43210)
with inh:
    check("darwin 进入后 active 为 True", inh.active is True)
    check("darwin 启动参数为 caffeinate -i -w <pid>",
          len(calls) == 1 and calls[0][0] == ["caffeinate", "-i", "-w", "43210"])

check("退出后 active 为 False", inh.active is False)
check("退出后调用 terminate()", procs[0].terminated == 1 and procs[0].killed == 0)
inh.stop()
check("重复 stop() 幂等", procs[0].terminated == 1)

print("== 块内抛异常仍会释放防休眠 ==")
procs2 = []
try:
    with SleepInhibitor(
        enabled=True, platform="darwin",
        popen_fn=lambda cmd, **kw: procs2.append(FakeProc()) or procs2[-1],
        pid=123,
    ):
        raise RuntimeError("boom")
except RuntimeError:
    pass
check("异常退出也调用 terminate()", len(procs2) == 1 and procs2[0].terminated == 1)

print("== caffeinate 缺失时不崩溃 ==")


def missing_popen(cmd, **kwargs):
    raise FileNotFoundError("no caffeinate")


inh_miss = SleepInhibitor(enabled=True, platform="darwin", popen_fn=missing_popen, pid=99)
with inh_miss:
    check("缺少命令时静默降级 active 为 False", inh_miss.active is False)

print("== Windows SetThreadExecutionState ==")
win_calls = []


class FakeKernel32:
    def SetThreadExecutionState(self, flags):
        win_calls.append(flags)
        return 1


class FakeWindll:
    kernel32 = FakeKernel32()


inh_win = SleepInhibitor(enabled=True, platform="win32", windll_fn=lambda: FakeWindll())
with inh_win:
    check("win32 进入后 active 为 True", inh_win.active is True)
    check("win32 设置 ES_CONTINUOUS | ES_SYSTEM_REQUIRED",
          win_calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED])
check("win32 退出恢复 ES_CONTINUOUS",
      win_calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS])
check("win32 退出后 active 为 False", inh_win.active is False)

print("== 禁用与不支持平台 ==")
noop_calls = []
with SleepInhibitor(enabled=False, platform="darwin", popen_fn=lambda *a, **k: noop_calls.append(a)) as inh_off:
    check("enabled=False 不激活", inh_off.active is False and not noop_calls)

with SleepInhibitor(enabled=True, platform="linux", popen_fn=lambda *a, **k: noop_calls.append(a)) as inh_lin:
    check("linux 安全空操作", inh_lin.active is False and not noop_calls)

print("== async with 支持 ==")


async def test_async():
    ap = []
    async with SleepInhibitor(
        enabled=True, platform="darwin",
        popen_fn=lambda cmd, **kw: ap.append(FakeProc()) or ap[-1],
        pid=777,
    ) as a_inh:
        check("async with 进入 active 为 True", a_inh.active is True)
    check("async with 退出清理进程", len(ap) == 1 and ap[0].terminated == 1 and a_inh.active is False)


asyncio.run(test_async())

if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("全部通过")
