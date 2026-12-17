# -*- coding: utf-8 -*-
"""起点 Electron 桌面客户端 CDP 驱动与统一驱动工厂。"""

from pathlib import Path
import subprocess
import tempfile

import fanqie_upload as fu
from platforms.qidian.driver_base import (
    PlaywrightQidianDriverBase,
    QidianDriver,
    QidianDriverError,
)
from platforms.qidian.driver_web import QidianWebDriver
from platforms.qidian.probe import find_qidian_app_candidates, probe_cdp_port
from platforms.qidian.selectors import QidianSelectors, load_selectors


class ElectronCDPDriver(PlaywrightQidianDriverBase):
    """通过 --remote-debugging-port + Playwright connect_over_cdp 接管桌面端。"""

    def __init__(
        self,
        *,
        app_path: str = "",
        port: int = 9223,
        headless: bool = False,
        selectors: QidianSelectors | None = None,
    ):
        super().__init__(selectors=selectors or load_selectors("electron"), headless=headless)
        self.app_path = app_path
        self.port = int(port)
        self._pw_ctx = None
        self._pw = None
        self._browser = None
        self._spawned_proc = None
        self._tmp_profile = None

    @property
    def driver_mode(self) -> str:
        return "electron"

    async def connect(self) -> None:
        if self._page is not None and await self.is_alive():
            return

        pre = await probe_cdp_port(self.port, timeout_s=0.4)
        if not pre["ok"]:
            cands = find_qidian_app_candidates(custom_path=self.app_path)
            if not cands:
                raise QidianDriverError(
                    "未在本机找到起点「作家助手」桌面客户端，请改用 web 驱动或指定客户端路径"
                )
            self._tmp_profile = tempfile.TemporaryDirectory(prefix="qidian_cdp_")
            cmd = [
                str(cands[0]),
                f"--remote-debugging-port={self.port}",
                f"--user-data-dir={self._tmp_profile.name}",
            ]
            self._spawned_proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            ready = await probe_cdp_port(self.port, timeout_s=10.0)
            if not ready["ok"]:
                await self.close()
                raise QidianDriverError(
                    "起点桌面客户端调试端口未响应（可能被 Electron Fuses 禁用），请切换 web 驱动"
                )

        self._pw_ctx = fu.async_playwright()
        self._pw = await self._pw_ctx.__aenter__()
        try:
            self._browser = await self._pw.chromium.connect_over_cdp(
                f"http://127.0.0.1:{self.port}"
            )
            pages = []
            for ctx in self._browser.contexts:
                pages.extend(ctx.pages)
            if not pages:
                raise QidianDriverError("已连接桌面端 CDP，但未找到可操作的渲染页面")
            self._page = pages[0]
            self._cdp = await self._page.context.new_cdp_session(self._page)
            await self._enable_focus_emulation()
        except Exception:
            await self.close()
            raise

    async def close(self) -> None:
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._pw_ctx is not None:
            try:
                await self._pw_ctx.__aexit__(None, None, None)
            except Exception:
                pass
            self._pw_ctx = None
            self._pw = None
        if self._spawned_proc is not None:
            try:
                if self._spawned_proc.poll() is None:
                    self._spawned_proc.terminate()
                    try:
                        self._spawned_proc.wait(timeout=3)
                    except Exception:
                        self._spawned_proc.kill()
            except Exception:
                pass
            self._spawned_proc = None
        if self._tmp_profile is not None:
            try:
                self._tmp_profile.cleanup()
            except Exception:
                pass
            self._tmp_profile = None
        self._page = None
        self._cdp = None


def create_qidian_driver(
    cfg: dict,
    *,
    account: str = "",
    probe_report: dict | None = None,
    base_dir: Path | None = None,
) -> QidianDriver:
    """根据配置与 Phase 0 探测结论实例化桌面端或网页版驱动。"""
    mode = (cfg or {}).get("driver", "auto")
    if mode == "electron":
        return ElectronCDPDriver(
            app_path=str((cfg or {}).get("app_path") or ""),
            port=int((cfg or {}).get("cdp_port") or 9223),
            headless=bool((cfg or {}).get("headless", False)),
        )
    if mode == "auto" and probe_report and probe_report.get("cdp_ok"):
        return ElectronCDPDriver(
            app_path=str((cfg or {}).get("app_path") or ""),
            port=int((cfg or {}).get("cdp_port") or 9223),
            headless=bool((cfg or {}).get("headless", False)),
        )
    return QidianWebDriver(
        account=account,
        base_dir=base_dir,
        headless=bool((cfg or {}).get("headless", False)),
    )
