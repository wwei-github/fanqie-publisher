# -*- coding: utf-8 -*-
"""起点驱动抽象协议与共享 Playwright DOM 交互基类。"""

from abc import ABC, abstractmethod
import asyncio
from dataclasses import dataclass, field
import re
import time

import fanqie_upload as fu
from platforms.qidian.selectors import (
    QidianSelectors,
    interpret_qidian_api_response,
    load_selectors,
)


class QidianDriverError(RuntimeError):
    """起点驱动层基础异常。"""


class QidianAuthRequiredError(QidianDriverError):
    """未登录或会话失效，需要人工登录。"""


class QidianCaptchaBlockedError(QidianDriverError):
    """遇到滑块或图形验证码，禁止自动绕过，需人工处理。"""


class QidianPublishRejectedError(QidianDriverError):
    """平台接口明确拒绝本次发布或保存。"""


@dataclass
class QidianBook:
    book_id: str
    name: str
    volumes: list = field(default_factory=list)
    status: str = ""


@dataclass
class QidianChapterEntry:
    chapter_id: str
    title: str
    volume: str = ""
    status: str = ""
    publish_time: str = ""


@dataclass
class QidianSubmitEvidence:
    ok: bool
    api_confirmed: bool = False
    state_confirmed: bool = False
    draft_id: str = ""
    chapter_id: str = ""
    message: str = ""


class QidianDriver(ABC):
    """统一 Electron CDP 桌面端与 write.qq.com 网页版的驱动接口。"""

    @property
    @abstractmethod
    def driver_mode(self) -> str:
        """返回 'electron' 或 'web'。"""

    @property
    @abstractmethod
    def cdp(self):
        """返回支持 async send(method, params) 的 CDP 会话对象。"""

    @abstractmethod
    async def connect(self) -> None:
        pass

    @abstractmethod
    async def close(self) -> None:
        pass

    @abstractmethod
    async def is_alive(self) -> bool:
        pass

    @abstractmethod
    async def check_login(self) -> bool:
        pass

    @abstractmethod
    async def has_captcha(self) -> bool:
        pass

    @abstractmethod
    async def wait_for_manual_auth(self, timeout_s: float = 300.0) -> bool:
        pass

    @abstractmethod
    async def list_books(self) -> list:
        pass

    @abstractmethod
    async def list_volumes(self, book_id: str) -> list:
        pass

    @abstractmethod
    async def open_new_chapter(self, book_id: str, volume_name: str = "") -> None:
        pass

    @abstractmethod
    async def open_draft(self, book_id: str, draft_id: str) -> bool:
        pass

    @abstractmethod
    async def focus_title(self) -> None:
        pass

    @abstractmethod
    async def focus_body(self, to_end: bool = True) -> None:
        pass

    @abstractmethod
    async def read_title(self) -> str:
        pass

    @abstractmethod
    async def read_body(self) -> str:
        pass

    @abstractmethod
    async def read_word_count(self) -> int:
        pass

    @abstractmethod
    async def clear_title(self) -> None:
        pass

    @abstractmethod
    async def clear_body(self) -> None:
        pass

    @abstractmethod
    async def save_draft(self) -> str:
        pass

    @abstractmethod
    async def publish_now(self) -> QidianSubmitEvidence:
        pass

    @abstractmethod
    async def schedule_publish(self, publish_dt: str) -> QidianSubmitEvidence:
        pass

    @abstractmethod
    async def fetch_chapter_list(self, book_id: str, volume_name: str = "") -> list:
        pass


class PlaywrightQidianDriverBase(QidianDriver):
    """基于 Playwright Page + CDPSession 的共享页面操作实现。"""

    def __init__(self, *, selectors: QidianSelectors | None = None, headless: bool = False):
        self.selectors = selectors or load_selectors("web")
        self.headless = bool(headless)
        self._page = None
        self._cdp = None

    @property
    def cdp(self):
        return self._cdp

    async def is_alive(self) -> bool:
        if self._page is None:
            return False
        try:
            return not self._page.is_closed()
        except Exception:
            return False

    async def _first_visible(self, selectors: tuple, timeout_ms: int = 2000):
        page = self._page
        if page is None:
            return None
        for sel in selectors:
            try:
                loc = page.locator(sel).first
                if await loc.count() > 0 and await loc.is_visible():
                    return loc
            except Exception:
                continue
        deadline = time.monotonic() + timeout_ms / 1000.0
        while time.monotonic() < deadline:
            for sel in selectors:
                try:
                    loc = page.locator(sel).first
                    if await loc.count() > 0 and await loc.is_visible():
                        return loc
                except Exception:
                    continue
            await asyncio.sleep(0.15)
        return None

    async def _click_button_by_texts(self, texts: tuple) -> bool:
        page = self._page
        if page is None:
            return False
        for txt in texts:
            for role in ("button", "link"):
                try:
                    loc = page.get_by_role(role, name=txt).first
                    if await loc.count() > 0 and await loc.is_visible():
                        await loc.click()
                        return True
                except Exception:
                    continue
            try:
                loc = page.locator(f"button:has-text('{txt}'), a:has-text('{txt}')").first
                if await loc.count() > 0 and await loc.is_visible():
                    await loc.click()
                    return True
            except Exception:
                continue
        return False

    async def has_captcha(self) -> bool:
        loc = await self._first_visible(self.selectors.captcha_selectors, timeout_ms=400)
        return loc is not None

    async def check_login(self) -> bool:
        page = self._page
        if page is None:
            return False
        cur_url = (page.url or "").lower()
        if any(pat in cur_url for pat in self.selectors.login_url_patterns):
            return False
        loc = await self._first_visible(self.selectors.login_dom_indicators, timeout_ms=400)
        return loc is None

    async def wait_for_manual_auth(self, timeout_s: float = 300.0) -> bool:
        deadline = time.monotonic() + max(5.0, float(timeout_s))
        fu.logger.info("请在弹出的起点窗口中完成登录或安全验证，完成后将自动继续...")
        while time.monotonic() < deadline:
            if await self.check_login() and not await self.has_captcha():
                return True
            await asyncio.sleep(1.0)
        return False

    async def list_books(self) -> list:
        page = self._page
        if page is None:
            return []
        try:
            await page.goto(self.selectors.book_list_url, wait_until="domcontentloaded")
            await asyncio.sleep(0.8)
        except Exception:
            pass
        raw = await page.evaluate(
            """(sels) => {
                const out = [];
                for (const sel of sels) {
                    const cards = document.querySelectorAll(sel);
                    if (!cards.length) continue;
                    for (const el of cards) {
                        const bid = el.getAttribute('data-book-id')
                            || el.getAttribute('data-bid')
                            || (el.querySelector('a[href]')?.getAttribute('href') || '').match(/(\\d{5,})/)?.[1]
                            || '';
                        const nameEl = el.querySelector('h3, h4, .book-name, .novel-name, .title, a');
                        const name = (nameEl ? nameEl.textContent : el.textContent || '').trim().split('\\n')[0].trim();
                        if (bid || name) out.push({ book_id: bid, name: name });
                    }
                    if (out.length) break;
                }
                return out;
            }""",
            list(self.selectors.book_card_selectors),
        )
        return [QidianBook(book_id=str(it.get("book_id") or ""), name=str(it.get("name") or "")) for it in (raw or [])]

    async def list_volumes(self, book_id: str) -> list:
        page = self._page
        if page is None:
            return []
        raw = await page.evaluate(
            """(sels) => {
                const names = [];
                for (const sel of sels) {
                    for (const el of document.querySelectorAll(sel)) {
                        const t = (el.textContent || '').trim().split('\\n')[0].trim();
                        if (t && !names.includes(t)) names.push(t);
                    }
                    if (names.length) break;
                }
                return names;
            }""",
            list(self.selectors.volume_selectors),
        )
        return list(raw or [])

    async def open_new_chapter(self, book_id: str, volume_name: str = "") -> None:
        if await self.has_captcha():
            raise QidianCaptchaBlockedError("检测到安全验证码，请人工完成后再继续")
        if not await self.check_login():
            raise QidianAuthRequiredError("起点登录状态已失效，请重新登录")
        if volume_name:
            await self._select_volume_if_present(volume_name)
        clicked = await self._click_button_by_texts(self.selectors.new_chapter_btn_texts)
        if not clicked:
            raise QidianDriverError("未能定位起点「新建章节」按钮，请确认页面停留在作品管理页")
        body_loc = await self._first_visible(self.selectors.body_editors, timeout_ms=8000)
        if body_loc is None:
            raise QidianDriverError("点击新建章节后未检测到编辑器正文区")

    async def _select_volume_if_present(self, volume_name: str) -> None:
        page = self._page
        if page is None or not volume_name:
            return
        try:
            loc = page.locator(f"text={volume_name}").first
            if await loc.count() > 0 and await loc.is_visible():
                await loc.click()
                await asyncio.sleep(0.3)
        except Exception:
            pass

    async def open_draft(self, book_id: str, draft_id: str) -> bool:
        page = self._page
        if page is None or not draft_id:
            return False
        try:
            loc = page.locator(f"[data-draft-id='{draft_id}'], [data-chapter-id='{draft_id}']").first
            if await loc.count() > 0 and await loc.is_visible():
                await loc.click()
                body_loc = await self._first_visible(self.selectors.body_editors, timeout_ms=6000)
                return body_loc is not None
        except Exception:
            return False
        return False

    async def focus_title(self) -> None:
        loc = await self._first_visible(self.selectors.title_inputs, timeout_ms=3000)
        if loc is None:
            raise QidianDriverError("未找到章节标题输入框")
        await loc.click()

    async def focus_body(self, to_end: bool = True) -> None:
        loc = await self._first_visible(self.selectors.body_editors, timeout_ms=3000)
        if loc is None:
            raise QidianDriverError("未找到章节正文编辑区")
        await loc.click()
        if to_end and self._page is not None:
            await self._page.evaluate(
                """(sels) => {
                    for (const sel of sels) {
                        const el = document.querySelector(sel);
                        if (!el) continue;
                        if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {
                            el.focus();
                            const n = (el.value || '').length;
                            el.setSelectionRange(n, n);
                            return;
                        }
                        el.focus();
                        const selObj = window.getSelection();
                        const range = document.createRange();
                        range.selectNodeContents(el);
                        range.collapse(false);
                        selObj.removeAllRanges();
                        selObj.addRange(range);
                        return;
                    }
                }""",
                list(self.selectors.body_editors),
            )

    async def read_title(self) -> str:
        if self._page is None:
            return ""
        val = await self._page.evaluate(
            """(sels) => {
                for (const sel of sels) {
                    const el = document.querySelector(sel);
                    if (el && el.offsetParent !== null) {
                        return (el.value !== undefined ? el.value : el.textContent) || '';
                    }
                }
                return '';
            }""",
            list(self.selectors.title_inputs),
        )
        return str(val or "")

    async def read_body(self) -> str:
        if self._page is None:
            return ""
        val = await self._page.evaluate(
            """(sels) => {
                for (const sel of sels) {
                    const el = document.querySelector(sel);
                    if (!el || el.offsetParent === null) continue;
                    if (el.tagName === 'TEXTAREA') return el.value || '';
                    return el.innerText || el.textContent || '';
                }
                return '';
            }""",
            list(self.selectors.body_editors),
        )
        return str(val or "")

    async def read_word_count(self) -> int:
        if self._page is None:
            return 0
        raw = await self._page.evaluate(
            """(sels) => {
                for (const sel of sels) {
                    const el = document.querySelector(sel);
                    if (el && el.offsetParent !== null) {
                        return el.textContent || '';
                    }
                }
                return '';
            }""",
            list(self.selectors.word_count_selectors),
        )
        m = re.search(r"(\d+)", str(raw or ""))
        if m:
            return int(m.group(1))
        body = await self.read_body()
        return len(re.sub(r"\s+", "", body))

    async def clear_title(self) -> None:
        if self._page is None:
            return
        await self._page.evaluate(
            """(sels) => {
                const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
                for (const sel of sels) {
                    const el = document.querySelector(sel);
                    if (!el || el.offsetParent === null) continue;
                    if (el.tagName === 'INPUT') {
                        setter.call(el, '');
                    } else if (el.tagName === 'TEXTAREA') {
                        el.value = '';
                    } else {
                        el.textContent = '';
                    }
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                    return;
                }
            }""",
            list(self.selectors.title_inputs),
        )

    async def clear_body(self) -> None:
        if self._page is None:
            return
        await self._page.evaluate(
            """(sels) => {
                for (const sel of sels) {
                    const el = document.querySelector(sel);
                    if (!el || el.offsetParent === null) continue;
                    if (el.tagName === 'TEXTAREA') {
                        el.value = '';
                    } else {
                        el.innerHTML = '';
                    }
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    return;
                }
            }""",
            list(self.selectors.body_editors),
        )

    async def _read_error_toast(self) -> str:
        if self._page is None:
            return ""
        txt = await self._page.evaluate(
            """(sels) => {
                for (const sel of sels) {
                    const el = document.querySelector(sel);
                    if (el && el.offsetParent !== null) {
                        const t = (el.textContent || '').trim();
                        if (t) return t;
                    }
                }
                return '';
            }""",
            list(self.selectors.error_toast_selectors),
        )
        return str(txt or "")

    async def save_draft(self) -> str:
        if await self.has_captcha():
            raise QidianCaptchaBlockedError("保存草稿时触发安全验证，请人工处理")
        clicked = await self._click_button_by_texts(self.selectors.save_draft_texts)
        if not clicked:
            raise QidianDriverError("未能定位「保存草稿」按钮")
        await asyncio.sleep(1.0)
        url = (self._page.url or "") if self._page is not None else ""
        m = re.search(r"draftId=(\w+)|/draft/(\w+)", url)
        if m:
            return m.group(1) or m.group(2) or ""
        return f"draft_{int(time.time())}"

    async def _submit_with_evidence(self, action_texts: tuple) -> QidianSubmitEvidence:
        page = self._page
        if page is None:
            return QidianSubmitEvidence(ok=False, message="浏览器页面未连接")
        if await self.has_captcha():
            raise QidianCaptchaBlockedError("发布时触发安全验证码，请人工完成后重试")

        captured = {"api_ok": False, "api_fail": "", "chapter_id": ""}

        async def _on_resp(resp):
            try:
                url = resp.url or ""
                if not any(p in url for p in self.selectors.publish_api_patterns):
                    return
                payload = None
                try:
                    payload = await resp.json()
                except Exception:
                    payload = None
                verdict, msg = interpret_qidian_api_response(resp.status, payload)
                if verdict == "ok":
                    captured["api_ok"] = True
                    if isinstance(payload, dict):
                        data = payload.get("data") or {}
                        if isinstance(data, dict):
                            captured["chapter_id"] = str(data.get("chapterId") or data.get("id") or "")
                elif verdict == "fail":
                    captured["api_fail"] = msg
            except Exception:
                pass

        page.on("response", _on_resp)
        try:
            if not await self._click_button_by_texts(action_texts):
                return QidianSubmitEvidence(ok=False, message="未找到发布入口按钮")
            await asyncio.sleep(0.5)
            await self._click_button_by_texts(self.selectors.confirm_submit_texts)

            deadline = time.monotonic() + 10.0
            before_url = page.url or ""
            while time.monotonic() < deadline:
                if captured["api_fail"]:
                    return QidianSubmitEvidence(ok=False, message=captured["api_fail"])
                toast_err = await self._read_error_toast()
                if toast_err:
                    return QidianSubmitEvidence(ok=False, message=toast_err)
                cur_url = page.url or ""
                state_moved = (cur_url != before_url) and ("publish" not in cur_url.lower() or "success" in cur_url.lower())
                if captured["api_ok"] or state_moved:
                    return QidianSubmitEvidence(
                        ok=True,
                        api_confirmed=captured["api_ok"],
                        state_confirmed=state_moved,
                        chapter_id=captured["chapter_id"],
                    )
                await asyncio.sleep(0.25)
            return QidianSubmitEvidence(ok=False, message="未收到发布成功接口回执或页面跳转确认")
        finally:
            try:
                page.remove_listener("response", _on_resp)
            except Exception:
                pass

    async def publish_now(self) -> QidianSubmitEvidence:
        return await self._submit_with_evidence(self.selectors.publish_btn_texts)

    async def schedule_publish(self, publish_dt: str) -> QidianSubmitEvidence:
        page = self._page
        if page is not None and publish_dt:
            try:
                dt_inp = page.locator("input[placeholder*='时间'], input[type='datetime-local']").first
                if await dt_inp.count() > 0 and await dt_inp.is_visible():
                    await dt_inp.fill(publish_dt)
            except Exception:
                pass
        return await self._submit_with_evidence(self.selectors.schedule_btn_texts)

    async def fetch_chapter_list(self, book_id: str, volume_name: str = "") -> list:
        page = self._page
        if page is None:
            return []
        raw = await page.evaluate(
            """(sels) => {
                const rows = [];
                for (const sel of sels) {
                    const els = document.querySelectorAll(sel);
                    if (!els.length) continue;
                    for (const el of els) {
                        const cid = el.getAttribute('data-chapter-id') || '';
                        const title = (el.querySelector('.title, .chapter-name, a')?.textContent || el.textContent || '').trim().split('\\n')[0].trim();
                        if (title) rows.push({ chapter_id: cid, title: title });
                    }
                    if (rows.length) break;
                }
                return rows;
            }""",
            list(self.selectors.chapter_row_selectors),
        )
        return [
            QidianChapterEntry(
                chapter_id=str(it.get("chapter_id") or ""),
                title=str(it.get("title") or ""),
                volume=volume_name,
            )
            for it in (raw or [])
        ]
