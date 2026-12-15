# -*- coding: utf-8 -*-
"""跨平台防休眠上下文管理器（macOS caffeinate / Windows SetThreadExecutionState）。"""

import ctypes
import os
import subprocess
import sys

import fanqie_upload as fu

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


class SleepInhibitor:
    """在长耗时拟人输入期间阻止系统空闲休眠（允许屏幕正常熄灭省电）。"""

    def __init__(
        self,
        enabled: bool = True,
        platform: str | None = None,
        popen_fn=None,
        windll_fn=None,
        pid: int | None = None,
    ):
        self.enabled = bool(enabled)
        self.platform = platform or sys.platform
        self._popen = popen_fn or subprocess.Popen
        self._windll_fn = windll_fn or (lambda: ctypes.windll)
        self._pid = int(pid if pid is not None else os.getpid())
        self._proc = None
        self._win_active = False
        self.active = False

    def start(self) -> bool:
        if not self.enabled or self.active:
            return self.active

        if self.platform == "darwin":
            try:
                self._proc = self._popen(
                    ["caffeinate", "-i", "-w", str(self._pid)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.active = True
            except (OSError, FileNotFoundError) as e:
                fu.logger.warning(f"无法启动防休眠进程 caffeinate ({e})，已跳过防休眠")
                self._proc = None
                self.active = False
            return self.active

        if self.platform == "win32":
            try:
                wd = self._windll_fn()
                wd.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
                self._win_active = True
                self.active = True
            except Exception as e:
                fu.logger.warning(f"无法设置 Windows 防休眠 ({e})，已跳过防休眠")
                self._win_active = False
                self.active = False
            return self.active

        return False

    def stop(self) -> None:
        if self._proc is not None:
            proc = self._proc
            self._proc = None
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except Exception:
                        proc.kill()
            except Exception:
                pass

        if self._win_active:
            self._win_active = False
            try:
                wd = self._windll_fn()
                wd.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
            except Exception:
                pass

        self.active = False

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.stop()
        return False

    async def __aenter__(self):
        self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.stop()
        return False
