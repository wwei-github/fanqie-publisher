# -*- coding: utf-8 -*-
"""起点断点续打台账与精确前缀安全校验。"""

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import time

import fanqie_upload as fu
from platforms.qidian.vocab import QIDIAN_CHECKPOINT_FILE_NAME


def normalize_text(text: str) -> str:
    """统一富文本编辑器常见的换行符、不间断空格与零宽字符差异。"""
    s = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\u00a0", " ")
    s = s.replace("\u200b", "").replace("\ufeff", "")
    return s


def longest_common_prefix_len(a: str, b: str) -> int:
    """返回两个字符串的最长公共前缀长度。"""
    limit = min(len(a), len(b))
    i = 0
    while i < limit and a[i] == b[i]:
        i += 1
    return i


def text_sha256(text: str) -> str:
    """计算归一化后正文的 UTF-8 SHA-256 摘要。"""
    norm = normalize_text(text)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


@dataclass
class QidianCheckpoint:
    book_id: str
    volume: str
    file: str
    chapter_num: str | None
    title: str
    draft_id: str
    typed_chars: int
    text_sha256: str
    driver_mode: str
    updated_at: str

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data) -> "QidianCheckpoint | None":
        if not isinstance(data, dict):
            return None
        required = (
            "book_id", "volume", "file", "title", "draft_id",
            "typed_chars", "text_sha256", "driver_mode", "updated_at",
        )
        for k in required:
            if k not in data:
                return None
        typed = data.get("typed_chars")
        if not isinstance(typed, int) or isinstance(typed, bool) or typed < 0:
            return None
        cnum = data.get("chapter_num")
        if cnum is not None:
            cnum = str(cnum)
        return cls(
            book_id=str(data["book_id"]),
            volume=str(data["volume"]),
            file=str(data["file"]),
            chapter_num=cnum,
            title=str(data["title"]),
            draft_id=str(data["draft_id"]),
            typed_chars=typed,
            text_sha256=str(data["text_sha256"]),
            driver_mode=str(data["driver_mode"]),
            updated_at=str(data["updated_at"]),
        )


class CheckpointStore:
    """原子读写 `.qidian_checkpoint.json` 台账，避免中断损坏断点。"""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else (fu.SCRIPT_DIR / QIDIAN_CHECKPOINT_FILE_NAME)

    def load(self) -> QidianCheckpoint | None:
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return None
        return QidianCheckpoint.from_dict(data)

    def save(self, cp: QidianCheckpoint) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cp.to_dict(), f, ensure_ascii=False, indent=2)
                f.write("\n")
            for attempt in range(fu.RENAME_RETRIES):
                try:
                    tmp.replace(self.path)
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

    def clear(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass


def evaluate_resume(
    cp: QidianCheckpoint | None,
    *,
    book_id: str,
    volume: str,
    file_name: str,
    target_body: str,
    editor_body: str,
) -> tuple[str, int, str]:
    """判定断点是否可安全续打，返回 (action, offset, reason)。"""
    if cp is None:
        return ("fresh", 0, "无匹配断点")
    if cp.book_id != str(book_id) or cp.volume != str(volume) or cp.file != str(file_name):
        return ("fresh", 0, "无匹配断点")
    if cp.text_sha256 != text_sha256(target_body):
        return ("conflict", 0, "本地原稿内容已变化，禁止直接续打以免拼接")

    norm_target = normalize_text(target_body)
    norm_editor = normalize_text(editor_body)
    if norm_editor == "":
        return ("fresh", 0, "线上草稿正文为空，从头开始")
    if norm_editor == norm_target:
        return ("complete", len(norm_target), "编辑器正文已完整匹配本地原稿")
    if norm_target.startswith(norm_editor):
        return ("resume", len(norm_editor), f"精确前缀匹配，将从第 {len(norm_editor)} 字继续")
    return ("conflict", 0, "编辑器现有正文与本地原稿前缀不一致，疑似被修改，拒绝盲目追加")


def evaluate_draft_content(
    target_body: str,
    editor_body: str,
    *,
    max_tail_trim: int = 35,
    min_prefix_for_trim: int = 20,
) -> tuple[str, int, int, str]:
    """比对线上草稿与本地原稿正文，返回 (action, offset, trim_n, reason)。

    action 取值：
    - 'fresh': 线上草稿正文为空，从第 0 字敲入
    - 'complete': 线上正文与本地原稿 100% 一致
    - 'resume': 线上正文是本地原稿的严格前缀，直接从 offset 续打
    - 'trim_resume': 前 >=min_prefix_for_trim 字匹配且末尾仅有 <=max_tail_trim 字异常残留（如切窗残留拼音），可回删 trim_n 字后从 offset 续打
    - 'conflict': 大段内容分歧，禁止盲目覆盖
    """
    norm_target = normalize_text(target_body)
    norm_editor = normalize_text(editor_body)
    if norm_editor == "":
        return ("fresh", 0, 0, "线上草稿正文为空，从头开始")
    if norm_editor == norm_target:
        return ("complete", len(norm_target), 0, "线上草稿正文已与本地原稿 100% 一致")
    if norm_target.startswith(norm_editor):
        return ("resume", len(norm_editor), 0, f"精确前缀匹配，将从第 {len(norm_editor)} 字继续")

    k = longest_common_prefix_len(norm_editor, norm_target)
    trim_n = len(norm_editor) - k
    if k >= min_prefix_for_trim and 0 < trim_n <= max_tail_trim and trim_n < k:
        return (
            "trim_resume",
            k,
            trim_n,
            f"前 {k} 字一致，末尾多出 {trim_n} 字异常残留，将回删重敲",
        )
    return (
        "conflict",
        k,
        trim_n,
        f"草稿内容与本地原稿在第 {k} 字后出现分歧（偏差 {trim_n} 字），拒绝盲目覆盖",
    )
