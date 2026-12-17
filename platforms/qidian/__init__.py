# -*- coding: utf-8 -*-
"""起点「作家助手」拟人逐字投稿核心模块。"""

from platforms.qidian.checkpoint import (
    CheckpointStore,
    QidianCheckpoint,
    evaluate_draft_content,
    evaluate_resume,
    normalize_text,
    text_sha256,
)
from platforms.qidian.cli import (
    attach_qidian_schedule,
    dispatch_qidian_command,
    load_qidian_chapters,
    register_qidian_subparser,
)
from platforms.qidian.driver_base import (
    PlaywrightQidianDriverBase,
    QidianAuthRequiredError,
    QidianBook,
    QidianCaptchaBlockedError,
    QidianChapterEntry,
    QidianDriver,
    QidianDriverError,
    QidianPublishRejectedError,
    QidianSubmitEvidence,
    parse_qidian_draft_items,
)
from platforms.qidian.driver_electron import (
    ElectronCDPDriver,
    create_qidian_driver,
)
from platforms.qidian.driver_web import (
    QidianWebDriver,
    qidian_auth_path,
    save_qidian_auth_atomic,
    scan_qidian_accounts,
)
from platforms.qidian.human_typer import (
    CadenceModel,
    HumanTyper,
    TypingConfig,
    TypingProgress,
    TypingResult,
    char_to_pinyin,
    is_cjk,
)
from platforms.qidian.power import SleepInhibitor
from platforms.qidian.probe import (
    find_qidian_app_candidates,
    format_probe_report,
    probe_cdp_port,
    probe_qidian_desktop,
)
from platforms.qidian.runner import (
    BatchResult,
    ChapterJob,
    QidianRunner,
    reconcile_published_chapters,
)
from platforms.qidian.selectors import (
    ELECTRON_SELECTORS,
    WEB_SELECTORS,
    QidianSelectors,
    interpret_qidian_api_response,
    load_selectors,
)
from platforms.qidian.vocab import (
    QIDIAN_AUTH_FILE_PREFIX,
    QIDIAN_CHECKPOINT_FILE_NAME,
    QIDIAN_DEFAULT_CONFIG,
    QIDIAN_MODE_SPEC,
    QIDIAN_VOCAB,
    QIDIAN_WEB_URL,
    normalize_qidian_config,
)

__all__ = [
    "BatchResult",
    "CadenceModel",
    "ChapterJob",
    "CheckpointStore",
    "ELECTRON_SELECTORS",
    "ElectronCDPDriver",
    "HumanTyper",
    "PlaywrightQidianDriverBase",
    "QIDIAN_AUTH_FILE_PREFIX",
    "QIDIAN_CHECKPOINT_FILE_NAME",
    "QIDIAN_DEFAULT_CONFIG",
    "QIDIAN_MODE_SPEC",
    "QIDIAN_VOCAB",
    "QIDIAN_WEB_URL",
    "QidianAuthRequiredError",
    "QidianBook",
    "QidianCaptchaBlockedError",
    "QidianChapterEntry",
    "QidianCheckpoint",
    "QidianDriver",
    "QidianDriverError",
    "QidianPublishRejectedError",
    "QidianRunner",
    "QidianSelectors",
    "QidianSubmitEvidence",
    "QidianWebDriver",
    "SleepInhibitor",
    "TypingConfig",
    "TypingProgress",
    "TypingResult",
    "WEB_SELECTORS",
    "attach_qidian_schedule",
    "char_to_pinyin",
    "create_qidian_driver",
    "dispatch_qidian_command",
    "evaluate_draft_content",
    "evaluate_resume",
    "find_qidian_app_candidates",
    "format_probe_report",
    "interpret_qidian_api_response",
    "is_cjk",
    "load_qidian_chapters",
    "load_selectors",
    "normalize_qidian_config",
    "normalize_text",
    "parse_qidian_draft_items",
    "probe_cdp_port",
    "probe_qidian_desktop",
    "qidian_auth_path",
    "reconcile_published_chapters",
    "register_qidian_subparser",
    "save_qidian_auth_atomic",
    "scan_qidian_accounts",
    "text_sha256",
]
