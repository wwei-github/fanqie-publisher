# -*- coding: utf-8 -*-
"""起点驱动抽象协议与共享 Playwright DOM 交互基类。"""

from abc import ABC, abstractmethod
import asyncio
from dataclasses import dataclass, field
import json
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


def clean_tinymce_body(raw: str) -> str:
    """规范化 TinyMCE 正文文本：空编辑器单换行折叠为空串，保留真实多行内容。"""
    s = (raw or "").replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\u200b", "").replace("\ufeff", "")
    if not s.strip():
        return ""
    if s.endswith("\n"):
        s = s[:-1]
    return s


def extract_qidian_draft_id(url: str) -> str:
    """从起点编辑器 URL 中提取真实草稿 ID；#ccid=-1 / #ccid=new 表示空白新章返回空串。"""
    u = str(url or "")
    m_ccid = re.search(r"#ccid=([A-Za-z0-9_-]+)", u)
    if m_ccid:
        cid = m_ccid.group(1)
        return "" if cid in ("-1", "new") else cid
    m_draft = re.search(r"(?:[?&]draftId=|/draft/)([A-Za-z0-9_-]+)", u)
    return (m_draft.group(1) if m_draft else "") or ""


def join_editor_blocks(blocks: list) -> str:
    """按 DOM 块级节点拼接编辑器正文（单 \\n 分段，保留刚按回车后的尾 \\n）。

    2026-12-17 实测：起点 write.qq.com 的 TinyMCE 把每段包在 <p>...</p> 中，
    浏览器对 <p> 的 innerText 会受 CSS 段落边距影响输出 \\n\\n 甚至末尾 \\n\\n\\n，
    导致打字纠偏误以为多出换行而发 Backspace 删掉空 <p>（出现 28 vs 29 字死锁）。
    直接按块级节点取值并用单个 \\n 拼接，可与本地原稿 \\n 换行 100% 对齐。
    """
    if not blocks:
        return ""
    cleaned = [
        (b or "")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\u200b", "")
        .replace("\ufeff", "")
        for b in blocks
    ]
    if len(cleaned) == 1 and cleaned[0] == "":
        return ""
    return "\n".join(cleaned)


_EXTRACT_RICH_BLOCKS_JS = """
const _extractBlocks = (el) => {
    if (!el) return null;
    const BLOCK_TAGS = new Set(['P', 'DIV', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'LI', 'BLOCKQUOTE']);
    const children = Array.from(el.childNodes || []);
    if (!children.some((n) => n.nodeType === 1 && BLOCK_TAGS.has(n.tagName))) {
        return null;
    }
    const lines = [];
    let inlineBuf = '';
    const flushInline = () => {
        if (inlineBuf.replace(/[\\s\\u200b\\ufeff]/g, '').length > 0) {
            lines.push(inlineBuf);
        }
        inlineBuf = '';
    };
    const blockText = (node) => {
        const clone = node.cloneNode(true);
        clone.querySelectorAll('br[data-mce-bogus="1"]').forEach((br) => br.remove());
        const txtNoBr = (clone.textContent || '').replace(/[\\u200b\\ufeff]/g, '');
        const brs = Array.from(clone.querySelectorAll('br'));
        if (!txtNoBr && brs.length <= 1) {
            return '';
        }
        const lastBr = brs.length ? brs[brs.length - 1] : null;
        if (lastBr && lastBr === clone.lastChild) {
            lastBr.remove();
        }
        clone.querySelectorAll('br').forEach((br) => br.replaceWith('\\n'));
        return clone.textContent || '';
    };
    for (const n of children) {
        if (n.nodeType === 1 && BLOCK_TAGS.has(n.tagName)) {
            flushInline();
            lines.push(blockText(n));
        } else if (n.nodeType === 1 && n.tagName === 'BR') {
            flushInline();
        } else {
            inlineBuf += n.textContent || '';
        }
    }
    flushInline();
    return lines;
};
"""


def parse_qidian_book_items(raw_items: list) -> list:
    """解析 write.qq.com 作品卡片列表（按 book_id 去重）。"""
    out = []
    seen = set()
    for it in raw_items or []:
        if not isinstance(it, dict):
            continue
        cbid = str(it.get("cbid") or it.get("book_id") or "").strip()
        meta = {}
        raw_meta = it.get("data_item") or ""
        if isinstance(raw_meta, dict):
            meta = raw_meta
        elif isinstance(raw_meta, str) and raw_meta.strip():
            try:
                parsed = json.loads(raw_meta)
                if isinstance(parsed, dict):
                    meta = parsed
            except (ValueError, json.JSONDecodeError):
                meta = {}
        if not cbid:
            cbid = str(meta.get("CBID") or meta.get("cbid") or "").strip()
        title = str(
            meta.get("title")
            or meta.get("booktitle")
            or meta.get("bookTitle")
            or meta.get("novelname")
            or it.get("fallback_title")
            or it.get("name")
            or ""
        ).strip()
        status = str(meta.get("statusName") or it.get("status") or "").strip()
        key = cbid or title
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(QidianBook(book_id=cbid, name=title or cbid, status=status))
    return out


def parse_qidian_draft_items(raw_items: list) -> list:
    """解析 write.qq.com 草稿箱条目（过滤 -1/new 占位并按 draft_id 去重）。"""
    out = []
    seen = set()
    for it in raw_items or []:
        if not isinstance(it, dict):
            continue
        did = str(it.get("id") or it.get("draft_id") or "").strip()
        title = str(it.get("title") or "").strip()
        if not did or did in ("-1", "new") or not title:
            continue
        if did in seen:
            continue
        seen.add(did)
        out.append(QidianChapterEntry(chapter_id=did, title=title, status="draft"))
    return out


def _strip_vol_prefix(name: str) -> str:
    return re.sub(r"^第[\d零一二三四五六七八九十百千万]+卷[：:\s]*", "", (name or "").strip()).strip()


def parse_qidian_volume_chapters(payload: dict, volume_name: str = "") -> tuple:
    """解析 getVolumeChapters 接口 JSON，返回 (volumes: list[str], chapters: list[QidianChapterEntry])。"""
    if not isinstance(payload, dict):
        return [], []
    res = payload.get("result")
    if not isinstance(res, dict):
        return [], []
    raw_vols = res.get("volumes")
    if not isinstance(raw_vols, list):
        return [], []

    want_raw = (volume_name or "").strip()
    want_norm = _strip_vol_prefix(want_raw)
    volumes = []
    entries = []

    for v in raw_vols:
        if not isinstance(v, dict):
            continue
        show_t = str(v.get("showtitle") or v.get("volumename") or "").strip()
        vol_n = str(v.get("volumename") or show_t).strip()
        if show_t and show_t not in volumes:
            volumes.append(show_t)
        if want_raw:
            if want_raw != show_t and want_raw != vol_n and want_norm != _strip_vol_prefix(vol_n):
                continue
        for ch in v.get("chapters") or []:
            if not isinstance(ch, dict):
                continue
            cid = str(ch.get("chapterid") or ch.get("ccid") or ch.get("id") or "")
            ctitle = str(ch.get("chaptertitle") or ch.get("title") or "").strip()
            if not ctitle:
                continue
            entries.append(
                QidianChapterEntry(
                    chapter_id=cid,
                    title=ctitle,
                    volume=show_t or vol_n,
                    status=str(ch.get("status") or ""),
                    publish_time=str(ch.get("publishtime") or ""),
                )
            )
    return volumes, entries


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

    async def list_drafts(self, book_id: str) -> list:
        """列出当前作品草稿箱中的已有草稿，默认返回空列表。"""
        return []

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

    def current_draft_id(self) -> str:
        """从当前页面 URL 提取起点自动保存/打开的草稿 ID（无则返回空串）。"""
        if self._page is None:
            return ""
        return extract_qidian_draft_id(self._page.url or "")

    async def _enable_focus_emulation(self) -> None:
        """开启 CDP 焦点模拟，避免用户切到其他窗口触发 blur 把未上屏拼音落进 DOM（2026-12-17 实测）。"""
        if self._cdp is None:
            return
        try:
            await self._cdp.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
        except Exception:
            pass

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
        if loc is not None:
            return False
        # 2026-12-17 实测：访问 write.qq.com 根路径未登录时不跳转且无 .login-box，
        # 必须以同源接口 getMajiaInfo 或明确的已登录路由作为真判据。
        if "write.qq.com" in cur_url and "/portal/dashboard" not in cur_url and "/portal/booknovels" not in cur_url:
            try:
                logged = await page.evaluate(
                    """async () => {
                        try {
                            const r = await fetch('/ccauthorweb/majia/getMajiaInfo', { credentials: 'include' });
                            if (!r.ok) return false;
                            const j = await r.json();
                            return (j && (j.returnCode === 2000 || j.code === '2000')
                                && j.result && Array.isArray(j.result.majiaList)
                                && j.result.majiaList.length > 0);
                        } catch (e) {
                            return false;
                        }
                    }"""
                )
                return bool(logged)
            except Exception:
                return False
        return True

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
        await page.goto(self.selectors.book_list_url, wait_until="domcontentloaded")
        # 等待重定向或作品列表异步渲染完成（最多 6 秒）
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            cur = (page.url or "").lower()
            if any(pat in cur for pat in self.selectors.login_url_patterns):
                raise QidianAuthRequiredError("起点登录状态已失效，请重新登录")
            if await self.has_captcha():
                raise QidianCaptchaBlockedError("检测到安全验证码，请人工完成后再重试")
            cnt = await page.evaluate(
                """(sels) => {
                    for (const s of sels) {
                        const n = document.querySelectorAll(s).length;
                        if (n > 0) return n;
                    }
                    return document.querySelectorAll('a[href*="/CBID/"]').length;
                }""",
                list(self.selectors.book_card_selectors),
            )
            if cnt and cnt > 0:
                break
            await asyncio.sleep(0.25)

        if not await self.check_login():
            raise QidianAuthRequiredError("起点登录状态已失效，请重新登录")

        raw = await page.evaluate(
            """(sels) => {
                const items = [];
                const lis = document.querySelectorAll('li[data-cbid]');
                for (const li of lis) {
                    const cbid = li.getAttribute('data-cbid') || '';
                    const dataItem = li.getAttribute('data-item') || '';
                    const lines = (li.innerText || '').split('\\n').map(x => x.trim()).filter(Boolean);
                    const fallback = lines.length >= 2 ? lines[1] : (lines[0] || '');
                    items.push({ cbid: cbid, data_item: dataItem, fallback_title: fallback });
                }
                if (items.length) return items;

                for (const sel of sels) {
                    const cards = document.querySelectorAll(sel);
                    if (!cards.length) continue;
                    for (const el of cards) {
                        const bid = el.getAttribute('data-cbid')
                            || el.getAttribute('data-book-id')
                            || el.getAttribute('data-bid')
                            || (el.querySelector('a[href]')?.getAttribute('href') || '').match(/(\\d{5,})/)?.[1]
                            || '';
                        const nameEl = el.querySelector('h3, h4, .book-name, .novel-name, .title, a');
                        const name = (nameEl ? nameEl.textContent : el.textContent || '').trim().split('\\n')[0].trim();
                        if (bid || name) items.push({ cbid: bid, data_item: el.getAttribute('data-item') || '', fallback_title: name });
                    }
                    if (items.length) return items;
                }

                for (const a of document.querySelectorAll('a[href*="/CBID/"]')) {
                    const m = (a.getAttribute('href') || '').match(/CBID\\/(\\d+)/);
                    if (m) items.push({ cbid: m[1], data_item: '', fallback_title: (a.innerText || '').trim() });
                }
                return items;
            }""",
            list(self.selectors.book_card_selectors),
        )
        return parse_qidian_book_items(raw or [])

    async def _fetch_volume_chapters_api(self, book_id: str, volume_name: str = "") -> tuple:
        page = self._page
        if page is None or not book_id:
            return [], []
        api_url = self.selectors.volume_chapters_api_tpl.format(book_id=book_id)
        try:
            payload = await page.evaluate(
                """async (u) => {
                    const r = await fetch(u, { credentials: 'include' });
                    if (!r.ok) return null;
                    return await r.json();
                }""",
                api_url,
            )
        except Exception:
            payload = None
        return parse_qidian_volume_chapters(payload, volume_name=volume_name)

    async def list_volumes(self, book_id: str) -> list:
        vols, _chs = await self._fetch_volume_chapters_api(book_id)
        if vols:
            return vols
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

    async def _get_body_frame(self):
        """查找 TinyMCE 正文 iframe（2026-12-17 实测为 name='mce_0_ifr'）。"""
        page = self._page
        if page is None:
            return None
        for fname in self.selectors.body_iframe_names:
            fr = page.frame(name=fname)
            if fr is not None:
                return fr
        for fr in page.frames:
            if fr == page.main_frame:
                continue
            try:
                has_tiny = await fr.evaluate(
                    "() => Boolean(document.querySelector('body#tinymce[contenteditable=\"true\"]'))"
                )
                if has_tiny:
                    return fr
            except Exception:
                continue
        return None

    async def _is_editor_empty(self) -> bool:
        title = (await self.read_title()).strip()
        body = (await self.read_body()).strip()
        return not title and not body

    async def _click_sidebar_new_chapter(self) -> bool:
        """展开折叠侧栏并点击「新建章节」（#ccid=new），找不到时回退文字按钮。"""
        page = self._page
        if page is not None:
            try:
                is_collapsed = await page.evaluate(
                    "() => document.querySelector('#root')?.classList.contains('sidebar-coll-on') || false"
                )
            except Exception:
                is_collapsed = False
            if is_collapsed:
                tog = await self._first_visible(self.selectors.sidebar_toggle_selectors, timeout_ms=1000)
                if tog is not None:
                    try:
                        await tog.click()
                        await asyncio.sleep(0.4)
                    except Exception:
                        pass

            link_loc = await self._first_visible(self.selectors.new_chapter_link_selectors, timeout_ms=1500)
            if link_loc is not None:
                try:
                    await link_loc.click()
                    await asyncio.sleep(0.6)
                    return True
                except Exception:
                    pass

        return await self._click_button_by_texts(self.selectors.new_chapter_btn_texts)

    async def open_new_chapter(self, book_id: str, volume_name: str = "") -> None:
        if self._page is None:
            raise QidianDriverError("浏览器页面未连接")
        if book_id:
            target = self.selectors.new_chapter_url_tpl.format(book_id=book_id)
            await self._page.goto(target, wait_until="domcontentloaded")
            await asyncio.sleep(0.8)
        if await self.has_captcha():
            raise QidianCaptchaBlockedError("检测到安全验证码，请人工完成后再继续")
        if not await self.check_login():
            raise QidianAuthRequiredError("起点登录状态已失效，请重新登录")

        deadline = time.monotonic() + 10.0
        ready = False
        while time.monotonic() < deadline:
            t_loc = await self._first_visible(self.selectors.title_inputs, timeout_ms=300)
            b_frame = await self._get_body_frame()
            b_loc = None if b_frame is not None else await self._first_visible(self.selectors.body_editors, timeout_ms=300)
            if t_loc is not None and (b_frame is not None or b_loc is not None):
                ready = True
                break
            await asyncio.sleep(0.25)

        if not ready:
            clicked = await self._click_sidebar_new_chapter()
            if clicked:
                b_frame = await self._get_body_frame()
                b_loc = None if b_frame is not None else await self._first_visible(self.selectors.body_editors, timeout_ms=6000)
                ready = b_frame is not None or b_loc is not None
        if not ready:
            raise QidianDriverError("未能定位起点章节编辑器（标题框或正文区未就绪）")

        # 2026-12-17 实测：草稿箱非空时 SPA 可能短暂先渲染旧草稿再响应 #ccid=new 切空；
        # 若等待 1.5s 后仍非空，展开左侧栏点击「新建章节」主动切换到空白新章（#ccid=-1）。
        if not await self._is_editor_empty():
            clear_wait = time.monotonic() + 1.5
            while time.monotonic() < clear_wait:
                await asyncio.sleep(0.25)
                if await self._is_editor_empty():
                    break
        if not await self._is_editor_empty():
            if await self._click_sidebar_new_chapter():
                switch_deadline = time.monotonic() + 4.0
                while time.monotonic() < switch_deadline:
                    if await self._is_editor_empty():
                        break
                    await asyncio.sleep(0.25)

        if volume_name:
            await self._select_volume_if_present(volume_name)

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

    async def list_drafts(self, book_id: str) -> list:
        """扫描左侧草稿箱列表（2026-12-17 实测：ol.tab-coll-draft li 随编辑器页自动装载）。"""
        page = self._page
        if page is None:
            return []
        cur_url = (page.url or "").lower()
        if book_id and f"/cbid/{str(book_id).lower()}" not in cur_url:
            target = self.selectors.new_chapter_url_tpl.format(book_id=book_id)
            await page.goto(target, wait_until="domcontentloaded")
            await asyncio.sleep(0.8)
            if await self.has_captcha():
                raise QidianCaptchaBlockedError("检测到安全验证码，请人工完成后再继续")
            if not await self.check_login():
                raise QidianAuthRequiredError("起点登录状态已失效，请重新登录")

        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            ready = await page.evaluate(
                """(sels) => {
                    for (const s of sels) {
                        if (document.querySelectorAll(s).length > 0) return true;
                    }
                    return Boolean(document.querySelector('#inputTitle, ol.tab-coll-draft'));
                }""",
                list(self.selectors.draft_row_selectors),
            )
            if ready:
                break
            await asyncio.sleep(0.2)

        raw = await page.evaluate(
            """(sels) => {
                for (const sel of sels) {
                    const els = document.querySelectorAll(sel);
                    if (!els.length) continue;
                    const out = [];
                    for (const el of els) {
                        const did = (el.id || el.getAttribute('data-draft-id') || '').trim();
                        const titleEl = el.querySelector('.tab-coll-title') || el.querySelector('.draft-title') || el.querySelector('a');
                        let title = '';
                        if (titleEl) {
                            title = (titleEl.getAttribute('title') || titleEl.textContent || '').trim();
                        } else {
                            title = (el.innerText || '').trim().split('\\n')[0].trim();
                        }
                        out.push({ id: did, title });
                    }
                    return out;
                }
                return [];
            }""",
            list(self.selectors.draft_row_selectors),
        )
        return parse_qidian_draft_items(raw or [])

    async def open_draft(self, book_id: str, draft_id: str) -> bool:
        page = self._page
        if page is None or not draft_id:
            return False
        try:
            if book_id:
                base = self.selectors.new_chapter_url_tpl.format(book_id=book_id).split("#", 1)[0]
                await page.goto(f"{base}#ccid={draft_id}", wait_until="domcontentloaded")
                await asyncio.sleep(0.8)
                deadline = time.monotonic() + 6.0
                partial_since = None
                while time.monotonic() < deadline:
                    b_frame = await self._get_body_frame()
                    b_loc = None if b_frame is not None else await self._first_visible(self.selectors.body_editors, timeout_ms=300)
                    if b_frame is not None or b_loc is not None:
                        t_now = (await self.read_title()).strip()
                        b_now = (await self.read_body()).strip()
                        if t_now and b_now:
                            return True
                        if t_now or b_now:
                            if partial_since is None:
                                partial_since = time.monotonic()
                            elif time.monotonic() - partial_since >= 1.0:
                                return True
                    await asyncio.sleep(0.25)

            loc = page.locator(
                f"li[id='{draft_id}'] a, a[href='#ccid={draft_id}'], "
                f"[data-draft-id='{draft_id}'], [data-chapter-id='{draft_id}']"
            ).first
            if await loc.count() > 0 and await loc.is_visible():
                await loc.click()
                await asyncio.sleep(0.8)
                b_frame = await self._get_body_frame()
                if b_frame is not None:
                    return True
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
        fr = await self._get_body_frame()
        if fr is not None:
            if self._page is not None:
                try:
                    already_focused = await self._page.evaluate(
                        """(sels) => {
                            const ae = document.activeElement;
                            if (!ae || ae.tagName !== 'IFRAME') return false;
                            if (ae.name === 'mce_0_ifr') return true;
                            return sels.some((s) => { try { return ae.matches(s); } catch (e) { return false; } });
                        }""",
                        list(self.selectors.body_iframe_selectors),
                    )
                except Exception:
                    already_focused = False
                if not already_focused:
                    try:
                        if_loc = await self._first_visible(self.selectors.body_iframe_selectors, timeout_ms=2000)
                        if if_loc is not None:
                            await if_loc.click()
                            await asyncio.sleep(0.05)
                    except Exception:
                        pass
            await fr.evaluate(
                """(toEnd) => {
                    const el = document.querySelector('body#tinymce[contenteditable="true"]') || document.body;
                    if (!el) return;
                    el.focus();
                    if (!toEnd) return;
                    const selObj = window.getSelection();
                    const range = document.createRange();
                    const target = el.lastElementChild || el;
                    const isEmptyBlock =
                        target !== el
                        && (target.textContent || '').replace(/[\\u200b\\ufeff]/g, '') === ''
                        && target.querySelectorAll('br').length <= 1;
                    if (isEmptyBlock) {
                        range.setStart(target, 0);
                        range.collapse(true);
                    } else {
                        range.selectNodeContents(target);
                        range.collapse(false);
                    }
                    selObj.removeAllRanges();
                    selObj.addRange(range);
                }""",
                bool(to_end),
            )
            return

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
        fr = await self._get_body_frame()
        if fr is not None:
            try:
                res = await fr.evaluate(
                    "() => {\n"
                    + _EXTRACT_RICH_BLOCKS_JS
                    + """
                    const el = document.querySelector('body#tinymce') || document.body;
                    if (!el) return { blocks: null, raw: '' };
                    const blocks = _extractBlocks(el);
                    if (Array.isArray(blocks)) return { blocks, raw: '' };
                    return { blocks: null, raw: el.innerText || el.textContent || '' };
                    }"""
                )
                if isinstance(res, dict) and isinstance(res.get("blocks"), list):
                    return join_editor_blocks(res["blocks"])
                return clean_tinymce_body(str((res or {}).get("raw") or ""))
            except Exception:
                pass
        if self._page is None:
            return ""
        res = await self._page.evaluate(
            "(sels) => {\n"
            + _EXTRACT_RICH_BLOCKS_JS
            + """
            for (const sel of sels) {
                const el = document.querySelector(sel);
                if (!el || el.offsetParent === null) continue;
                if (el.tagName === 'TEXTAREA') {
                    return { kind: 'textarea', raw: el.value || '' };
                }
                const blocks = _extractBlocks(el);
                if (Array.isArray(blocks)) return { kind: 'blocks', blocks };
                return { kind: 'raw', raw: el.innerText || el.textContent || '' };
            }
            return { kind: 'raw', raw: '' };
            }""",
            list(self.selectors.body_editors),
        )
        if isinstance(res, dict):
            kind = res.get("kind")
            if kind == "blocks" and isinstance(res.get("blocks"), list):
                return join_editor_blocks(res["blocks"])
            if kind == "textarea":
                return (
                    str(res.get("raw") or "")
                    .replace("\r\n", "\n")
                    .replace("\r", "\n")
                    .replace("\u200b", "")
                    .replace("\ufeff", "")
                )
            return clean_tinymce_body(str(res.get("raw") or ""))
        return ""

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
        fr = await self._get_body_frame()
        if fr is not None:
            try:
                await fr.evaluate(
                    """() => {
                        const el = document.querySelector('body#tinymce') || document.body;
                        if (!el) return;
                        el.innerHTML = '<p><br></p>';
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                    }"""
                )
                return
            except Exception:
                pass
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
        did = extract_qidian_draft_id(url)
        if did:
            return did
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
        _vols, api_entries = await self._fetch_volume_chapters_api(book_id, volume_name=volume_name)
        if api_entries:
            return api_entries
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
