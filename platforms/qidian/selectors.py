# -*- coding: utf-8 -*-
"""起点（阅文作家专区 write.qq.com / 桌面端）选择器与接口判定规则。"""

from dataclasses import dataclass, fields
import json
from pathlib import Path

from platforms.qidian.vocab import QIDIAN_WEB_URL


@dataclass(frozen=True)
class QidianSelectors:
    home_url: str = QIDIAN_WEB_URL
    login_url_patterns: tuple = ("passport", "login", "aq.qq.com", "ptlogin")
    login_dom_indicators: tuple = (
        ".login-box",
        "#login-panel",
        "iframe[src*='ptlogin']",
        "iframe[src*='passport']",
    )
    captcha_selectors: tuple = (
        "#tcaptcha_iframe",
        "iframe[src*='captcha']",
        "iframe[src*='tcaptcha']",
        ".geetest_widget",
        ".tc-captcha",
    )
    book_list_url: str = "https://write.qq.com/portal/bookManage"
    book_card_selectors: tuple = (
        ".book-item",
        ".novel-item",
        "[data-book-id]",
        ".works-list .works-item",
    )
    new_chapter_btn_texts: tuple = ("写新章节", "新建章节", "新增章节", "+ 新建章节")
    volume_selectors: tuple = (
        ".volume-select",
        ".volume-list .volume-item",
        "[data-volume-id]",
        ".chapter-volume-select",
    )
    title_inputs: tuple = (
        "input[placeholder*='章节名']",
        "input[placeholder*='标题']",
        "textarea[placeholder*='标题']",
        ".chapter-title input",
        "[data-testid='chapter-title']",
    )
    body_editors: tuple = (
        ".ProseMirror",
        "[contenteditable='true'][role='textbox']",
        ".ql-editor",
        ".editor-content [contenteditable='true']",
        "textarea[placeholder*='正文']",
        "[contenteditable='true']",
    )
    word_count_selectors: tuple = (
        ".word-count",
        ".chapter-word-count",
        "[class*='wordCount']",
        "[class*='word-count']",
    )
    save_draft_texts: tuple = ("存草稿", "保存草稿", "保存")
    publish_btn_texts: tuple = ("发布", "立即发布", "发表")
    schedule_btn_texts: tuple = ("定时发布", "设置定时")
    confirm_submit_texts: tuple = ("确认发布", "确认提交", "确定发布", "确定")
    error_toast_selectors: tuple = (
        ".ant-message-error",
        ".el-message--error",
        ".toast-error",
        ".writer-toast",
        "[role='alert']",
    )
    publish_api_patterns: tuple = (
        "chapter/publish",
        "chapter/save",
        "addChapter",
        "publishChapter",
        "saveDraft",
    )
    chapter_list_api_patterns: tuple = (
        "chapter/list",
        "chapterList",
        "getChapterList",
    )
    chapter_row_selectors: tuple = (
        ".chapter-item",
        ".chapter-list tr",
        "[data-chapter-id]",
    )
    draft_row_selectors: tuple = (
        ".draft-item",
        ".draft-list tr",
        "[data-draft-id]",
    )


WEB_SELECTORS = QidianSelectors()
ELECTRON_SELECTORS = QidianSelectors(
    home_url="https://write.qq.com/",
)


def load_selectors(mode: str = "web", override_path: Path | None = None) -> QidianSelectors:
    """加载指定驱动的默认选择器，可选读取本地 JSON 覆盖文件。"""
    base = ELECTRON_SELECTORS if mode == "electron" else WEB_SELECTORS
    if override_path is None:
        return base
    p = Path(override_path)
    if not p.exists():
        return base
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return base
    if not isinstance(raw, dict):
        return base

    kwargs = {}
    for f in fields(QidianSelectors):
        cur = getattr(base, f.name)
        if f.name not in raw:
            kwargs[f.name] = cur
            continue
        val = raw[f.name]
        if isinstance(cur, tuple):
            if isinstance(val, (list, tuple)):
                kwargs[f.name] = tuple(str(x) for x in val)
            else:
                kwargs[f.name] = cur
        elif isinstance(cur, str):
            kwargs[f.name] = str(val) if val is not None else cur
        else:
            kwargs[f.name] = cur
    return QidianSelectors(**kwargs)


def interpret_qidian_api_response(status: int, payload: dict | None) -> tuple[str, str]:
    """判定起点提交/保存接口响应，返回 ('ok'|'fail'|'unknown', detail)。"""
    if status < 200 or status >= 400:
        return ("fail", f"HTTP {status}")
    if not isinstance(payload, dict):
        return ("unknown", "")

    for key in ("code", "returnCode", "ret", "status"):
        if key not in payload:
            continue
        val = payload[key]
        if isinstance(val, bool):
            continue
        if val == 0 or str(val).strip() == "0":
            return ("ok", "")
        reason = ""
        for msg_key in ("msg", "message", "returnMsg", "info", "errMsg"):
            mv = payload.get(msg_key)
            if isinstance(mv, str) and mv.strip():
                reason = mv.strip()
                break
        return ("fail", reason or f"接口返回错误码 {val}")

    return ("unknown", "")
