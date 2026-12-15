# -*- coding: utf-8 -*-
"""起点「作家助手」拟人逐字投稿核心模块。"""

from platforms.qidian.checkpoint import (
    CheckpointStore,
    QidianCheckpoint,
    evaluate_resume,
    normalize_text,
    text_sha256,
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
    "CadenceModel",
    "CheckpointStore",
    "HumanTyper",
    "QIDIAN_AUTH_FILE_PREFIX",
    "QIDIAN_CHECKPOINT_FILE_NAME",
    "QIDIAN_DEFAULT_CONFIG",
    "QIDIAN_MODE_SPEC",
    "QIDIAN_VOCAB",
    "QIDIAN_WEB_URL",
    "QidianCheckpoint",
    "SleepInhibitor",
    "TypingConfig",
    "TypingProgress",
    "TypingResult",
    "char_to_pinyin",
    "evaluate_resume",
    "find_qidian_app_candidates",
    "format_probe_report",
    "is_cjk",
    "normalize_qidian_config",
    "normalize_text",
    "probe_cdp_port",
    "probe_qidian_desktop",
    "text_sha256",
]
