# -*- coding: utf-8 -*-
"""起点网页版驱动（write.qq.com，与桌面端同账号云同步）与独立登录态存储。"""

import json
import os
from pathlib import Path
import re
import time

import fanqie_upload as fu
from platforms.qidian.driver_base import PlaywrightQidianDriverBase
from platforms.qidian.selectors import QidianSelectors, load_selectors
from platforms.qidian.vocab import QIDIAN_AUTH_FILE_PREFIX


def _sanitize_account_name(name: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]+", "_", (name or "").strip())
    return cleaned.strip("._-")


def qidian_auth_path(account: str = "", base_dir: Path | None = None) -> Path:
    """返回起点登录态文件路径（与番茄 .auth_state.json 完全隔离）。"""
    root = Path(base_dir) if base_dir is not None else fu.SCRIPT_DIR
    safe = _sanitize_account_name(account)
    if not safe:
        return root / f"{QIDIAN_AUTH_FILE_PREFIX}.json"
    return root / f"{QIDIAN_AUTH_FILE_PREFIX}_{safe}.json"


def scan_qidian_accounts(base_dir: Path | None = None) -> list:
    """扫描已保存的起点命名账号，排除默认文件 .auth_qidian.json。"""
    root = Path(base_dir) if base_dir is not None else fu.SCRIPT_DIR
    names = []
    prefix = f"{QIDIAN_AUTH_FILE_PREFIX}_"
    default_name = f"{QIDIAN_AUTH_FILE_PREFIX}.json"
    for p in sorted(root.glob(f"{QIDIAN_AUTH_FILE_PREFIX}*.json")):
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
        if p.name == default_name or not p.name.startswith(prefix):
            continue
        name = p.name[len(prefix):-len(".json")]
        if name:
            names.append(name)
    return names


def save_qidian_auth_atomic(storage_dict: dict, path: Path) -> None:
    """以 0600 权限原子落盘起点登录态，防止明文 cookie 残留或损坏。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(storage_dict, f, ensure_ascii=False, indent=2)
            f.write("\n")
        for attempt in range(fu.RENAME_RETRIES):
            try:
                tmp.replace(path)
                try:
                    os.chmod(path, 0o600)
                except OSError:
                    pass
                return
            except PermissionError:
                if attempt == fu.RENAME_RETRIES - 1:
                    raise
                time.sleep(fu.RENAME_BACKOFF_S * (attempt + 1))
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        raise


class QidianWebDriver(PlaywrightQidianDriverBase):
    """基于 Playwright Chromium 驱动 write.qq.com 网页版（后台不抢焦点）。"""

    def __init__(
        self,
        *,
        account: str = "",
        base_dir: Path | None = None,
        headless: bool = False,
        selectors: QidianSelectors | None = None,
    ):
        super().__init__(selectors=selectors or load_selectors("web"), headless=headless)
        self.account = account
        self.auth_path = qidian_auth_path(account=account, base_dir=base_dir)
        self._pw_ctx = None
        self._pw = None
        self._browser = None
        self._context = None

    @property
    def driver_mode(self) -> str:
        return "web"

    async def connect(self) -> None:
        if self._page is not None and await self.is_alive():
            return
        local_browsers = fu.SCRIPT_DIR / ".playwright-browsers"
        if local_browsers.is_dir():
            os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(local_browsers))
        self._pw_ctx = fu.async_playwright()
        self._pw = await self._pw_ctx.__aenter__()
        self._browser = await self._pw.chromium.launch(headless=self.headless)
        try:
            if self.auth_path.exists():
                try:
                    self._context = await self._browser.new_context(
                        storage_state=str(self.auth_path)
                    )
                except Exception as e:
                    fu.logger.warning(f"起点登录状态文件无法加载({e})，已切换全新会话")
                    self._context = await self._browser.new_context()
            else:
                self._context = await self._browser.new_context()
            self._page = await self._context.new_page()
            self._cdp = await self._context.new_cdp_session(self._page)
            await self._enable_focus_emulation()
            await self._page.goto(self.selectors.home_url, wait_until="domcontentloaded")
        except Exception:
            await self.close()
            raise

    async def save_auth(self) -> None:
        if self._context is None:
            return
        try:
            state = await self._context.storage_state()
            save_qidian_auth_atomic(state, self.auth_path)
        except Exception as e:
            fu.logger.warning(f"保存起点登录态失败: {e}")

    async def close(self) -> None:
        try:
            await self.save_auth()
        finally:
            if self._browser is not None:
                await fu.close_browser_safely(self._browser)
                self._browser = None
            if self._pw_ctx is not None:
                try:
                    await self._pw_ctx.__aexit__(None, None, None)
                except Exception:
                    pass
                self._pw_ctx = None
                self._pw = None
            self._context = None
            self._page = None
            self._cdp = None
