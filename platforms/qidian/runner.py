# -*- coding: utf-8 -*-
"""起点全流程批量发布编排器：断点续打、段级纠偏、防休眠与两道防线对账。"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
import re
import threading

import fanqie_upload as fu
from platforms.qidian.checkpoint import (
    CheckpointStore,
    QidianCheckpoint,
    evaluate_draft_content,
    evaluate_resume,
    longest_common_prefix_len,
    normalize_text,
    text_sha256,
)
from platforms.qidian.driver_base import (
    QidianAuthRequiredError,
    QidianCaptchaBlockedError,
    QidianDriver,
    QidianDriverError,
)
from platforms.qidian.human_typer import HumanTyper, TypingConfig
from platforms.qidian.power import SleepInhibitor


@dataclass
class ChapterJob:
    file: str
    chapter_num: str | None
    title: str
    body: str
    schedule_dt: str = ""


@dataclass
class BatchResult:
    ok: bool
    status: str
    success: int
    failed: int
    skipped: int
    total: int
    fail_list: list = field(default_factory=list)
    fail_hint: str = ""
    reconcile_missing: list = field(default_factory=list)
    summary: str = ""
    driver_mode: str = "web"
    conflict_detail: str = ""


def _norm_title_for_match(title: str) -> str:
    s = re.sub(r"\s+", "", (title or "").strip())
    s = re.sub(r"^第[\d零一二三四五六七八九十百千万]+章[：:\s]*", "", s)
    return s


def find_matching_draft(job: ChapterJob, drafts: list):
    """按标题（优先完整匹配，其次去章号后缀且章号不冲突）匹配草稿箱中已有草稿。"""
    if not drafts:
        return None
    want_raw = re.sub(r"\s+", "", (job.title or "").strip())
    want_norm = _norm_title_for_match(job.title)
    want_cnum = str(job.chapter_num).strip() if job.chapter_num else ""

    for ent in drafts:
        et_raw = re.sub(r"\s+", "", (getattr(ent, "title", "") or "").strip())
        if want_raw and et_raw == want_raw:
            return ent

    if not want_norm:
        return None
    for ent in drafts:
        raw_t = (getattr(ent, "title", "") or "").strip()
        if _norm_title_for_match(raw_t) != want_norm:
            continue
        ent_cnum = fu._extract_chapter_num(raw_t)
        if want_cnum and ent_cnum and str(ent_cnum) != want_cnum:
            continue
        return ent
    return None


def reconcile_published_chapters(succeeded_jobs: list, online_entries: list) -> list:
    """比对批内记成功的章节与平台真实章节列表，返回平台上找不到的章标签。"""
    raw_titles = set()
    stripped_titles = set()
    for ent in online_entries:
        t = re.sub(r"\s+", "", (getattr(ent, "title", "") or "").strip())
        if t:
            raw_titles.add(t)
            stripped_titles.add(_norm_title_for_match(t))

    missing = []
    for job in succeeded_jobs:
        jt_raw = re.sub(r"\s+", "", (job.title or "").strip())
        jt_norm = _norm_title_for_match(job.title)
        if jt_raw in raw_titles or (jt_norm and jt_norm in stripped_titles):
            continue
        label = f"第{job.chapter_num}章 {job.title}" if job.chapter_num else job.title
        missing.append(label)
    return missing


_MAX_LOCAL_HEAL_CHARS = 35


def _chapter_label(job: ChapterJob) -> str:
    if job.chapter_num:
        return str(job.chapter_num)
    return job.title or job.file


class QidianRunner:
    """负责协调驱动、拟人打字机、断点台账、防休眠与两道发布防线。"""

    def __init__(
        self,
        driver: QidianDriver,
        typing_cfg: TypingConfig | None = None,
        *,
        checkpoint_store: CheckpointStore | None = None,
        prevent_sleep: bool = True,
        sleep_inhibitor_factory=None,
        max_retries: int = 2,
    ):
        self.driver = driver
        self.typing_cfg = typing_cfg or TypingConfig()
        self.checkpoint_store = checkpoint_store or CheckpointStore()
        self.prevent_sleep = bool(prevent_sleep)
        self._sleep_factory = sleep_inhibitor_factory or SleepInhibitor
        self.max_retries = max(0, int(max_retries))
        self._paused = threading.Event()
        self._stop_requested = threading.Event()

    def pause(self) -> None:
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    def request_stop(self) -> None:
        self._stop_requested.set()
        self._paused.clear()

    async def _send_backspace_cdp(self) -> None:
        cdp = self.driver.cdp
        for etype in ("rawKeyDown", "keyUp"):
            await cdp.send(
                "Input.dispatchKeyEvent",
                {
                    "type": etype,
                    "key": "Backspace",
                    "code": "Backspace",
                    "windowsVirtualKeyCode": 8,
                    "nativeVirtualKeyCode": 8,
                },
            )

    async def _send_backspaces(self, count: int) -> None:
        pace_s = 0.02 if self.typing_cfg.time_scale > 0 else 0.0
        for _ in range(max(0, count)):
            await self._send_backspace_cdp()
            if pace_s > 0:
                await asyncio.sleep(pace_s)

    async def _backspace_to_prefix(self, expected_prefix: str, trim_n: int) -> str:
        """聚焦末尾退格并验证结果；若因编辑器吞键导致仍多出字符则补退一轮。"""
        if trim_n > 0:
            await self.driver.focus_body(to_end=True)
            await self._send_backspaces(trim_n)
        after_del = normalize_text(await self.driver.read_body())
        extra = len(after_del) - len(expected_prefix)
        if 0 < extra <= _MAX_LOCAL_HEAL_CHARS:
            await self.driver.focus_body(to_end=True)
            await self._send_backspaces(extra)
            after_del = normalize_text(await self.driver.read_body())
        return after_del

    async def _heal_body_tail(self, expected_prefix: str, *, max_attempts: int = 3) -> str:
        """读取编辑器当前正文并对比期望前缀，允许末尾小偏差局部纠偏（含退格校验与重试）。"""
        actual2 = ""
        for attempt in range(max(1, int(max_attempts))):
            actual = normalize_text(await self.driver.read_body())
            if actual == expected_prefix:
                return actual

            k = longest_common_prefix_len(actual, expected_prefix)
            del_n = len(actual) - k
            add_tail = expected_prefix[k:]
            if del_n > _MAX_LOCAL_HEAL_CHARS or len(add_tail) > _MAX_LOCAL_HEAL_CHARS:
                raise QidianDriverError(
                    f"正文回读偏差过大（需回退 {del_n} 字、补齐 {len(add_tail)} 字），已中止以防发出错稿"
                )

            if del_n > 0:
                after_del = await self._backspace_to_prefix(expected_prefix[:k], del_n)
                k2 = longest_common_prefix_len(after_del, expected_prefix)
                if after_del != expected_prefix[:k2]:
                    # 退格后仍残留未清理的脏前缀：进入下一轮先继续回删再补字，避免脏字夹在中间
                    actual2 = after_del
                    if attempt < max_attempts - 1:
                        continue
                    break
                add_tail = expected_prefix[k2:]

            if add_tail:
                heal_cfg = TypingConfig(
                    wpm_min=self.typing_cfg.wpm_min,
                    wpm_max=self.typing_cfg.wpm_max,
                    typo_rate=0.0,
                    ime_mode="direct",
                    enable_long_pauses=False,
                    time_scale=self.typing_cfg.time_scale,
                )
                heal_typer = HumanTyper(self.driver.cdp, heal_cfg)
                await heal_typer.type_text(add_tail, is_title=True)

            actual2 = normalize_text(await self.driver.read_body())
            if actual2 == expected_prefix:
                return actual2

        fu.logger.warning(
            f"  正文纠偏失败详情: actual_tail={actual2[-25:]!r}, expected_tail={expected_prefix[-25:]!r}"
        )
        raise QidianDriverError(
            f"正文局部纠偏后仍不一致（实读 {len(actual2)} 字，预期 {len(expected_prefix)} 字）"
        )

    async def _trim_draft_tail(self, expected_prefix: str, trim_n: int) -> bool:
        """回删草稿末尾异常残留字并回读校验是否 100% 回到预期前缀。"""
        actual = await self._backspace_to_prefix(expected_prefix, trim_n)
        return actual == expected_prefix

    async def _type_title_verified(self, title: str) -> None:
        want = (title or "").strip()
        if not want:
            return
        title_cfg = TypingConfig(
            wpm_min=max(80, self.typing_cfg.wpm_min),
            wpm_max=max(120, self.typing_cfg.wpm_max),
            typo_rate=0.0,
            enable_long_pauses=False,
            time_scale=self.typing_cfg.time_scale,
        )
        for _ in range(3):
            cur = (await self.driver.read_title()).strip()
            if cur == want:
                return
            if cur:
                await self.driver.clear_title()
            await self.driver.focus_title()
            typer = HumanTyper(self.driver.cdp, title_cfg)
            await typer.type_text(want, is_title=True)
            if (await self.driver.read_title()).strip() == want:
                return
        got = (await self.driver.read_title()).strip()
        raise QidianDriverError(f"标题写入校验失败（读到 {got!r}，应为 {want!r}）")

    async def _submit_chapter(self, book_id: str, volume: str, job: ChapterJob, mode: str) -> str:
        """执行存草稿或发布（含防线 1 提交确认与重前防重检查）。"""
        if mode == "draft":
            return await self.driver.save_draft()

        last_err = "未收到发布成功确认"
        for attempt in range(self.max_retries + 1):
            if attempt > 0:
                online = await self.driver.fetch_chapter_list(book_id, volume)
                if not reconcile_published_chapters([job], online):
                    fu.logger.info(f"  重试前对账发现「{job.title}」已在平台落地，跳过重复提交")
                    return ""

            if mode == "schedule":
                ev = await self.driver.schedule_publish(job.schedule_dt)
            else:
                ev = await self.driver.publish_now()

            if ev.ok and (ev.api_confirmed or ev.state_confirmed):
                return ev.chapter_id or ""
            last_err = ev.message or "未收到发布接口确认或状态迁移"

        raise QidianDriverError(last_err)

    def _build_abort_result(
        self,
        *,
        status: str,
        success: int,
        skipped: int,
        total: int,
        remaining_jobs: list,
        first_reason: str,
        conflict_detail: str = "",
    ) -> BatchResult:
        fail_list = []
        nums = []
        for idx, job in enumerate(remaining_jobs):
            lbl = _chapter_label(job)
            reason = first_reason if idx == 0 else "前置章节失败，已中止整批未处理"
            fail_list.append((lbl, reason))
            if job.chapter_num and str(job.chapter_num).isdigit():
                nums.append(int(job.chapter_num))
        fail_hint = fu.compress_chapter_nums(nums) or ""
        return BatchResult(
            ok=False,
            status=status,
            success=success,
            failed=len(fail_list),
            skipped=skipped,
            total=total,
            fail_list=fail_list,
            fail_hint=fail_hint,
            reconcile_missing=[],
            summary=f"已中止！成功: {success}，失败/未处理: {len(fail_list)}（原因: {first_reason}）",
            driver_mode=self.driver.driver_mode,
            conflict_detail=conflict_detail,
        )

    async def run_batch(
        self,
        *,
        book_id: str,
        volume: str,
        chapters: list,
        mode: str = "draft",
        resume_policy: str = "ask",
        is_paused=None,
        is_cancelled=None,
        on_batch_progress=None,
        on_typing_progress=None,
        on_event=None,
    ) -> BatchResult:
        """按既定安全规则执行起点批量逐字投稿与发布对账。"""
        self._paused.clear()
        self._stop_requested.clear()

        def _paused_now() -> bool:
            return self._paused.is_set() or bool(is_paused and is_paused())

        def _cancelled_now() -> bool:
            return self._stop_requested.is_set() or bool(is_cancelled and is_cancelled())

        def _emit(kind: str, msg: str):
            if on_event:
                on_event(kind, msg)

        total = len(chapters)
        success = 0
        skipped = 0
        succeeded_jobs = []

        async with self._sleep_factory(enabled=self.prevent_sleep):
            await self.driver.connect()
            try:
                if await self.driver.has_captcha():
                    msg = "检测到安全验证码，请在客户端/浏览器窗口中人工完成后重试"
                    _emit("warning", msg)
                    return BatchResult(
                        ok=False, status="auth_required", success=0, failed=0,
                        skipped=0, total=total, summary=msg,
                        driver_mode=self.driver.driver_mode,
                    )
                if not await self.driver.check_login():
                    msg = "起点账号尚未登录或会话已失效，请先完成登录"
                    _emit("warning", msg)
                    return BatchResult(
                        ok=False, status="auth_required", success=0, failed=0,
                        skipped=0, total=total, summary=msg,
                        driver_mode=self.driver.driver_mode,
                    )

                for idx, job in enumerate(chapters):
                    if _cancelled_now():
                        return BatchResult(
                            ok=True, status="stopped", success=success, failed=0,
                            skipped=skipped, total=total,
                            summary=f"已停止，已完成 {success}/{total} 章",
                            driver_mode=self.driver.driver_mode,
                        )

                    norm_body = normalize_text(job.body)
                    body_sha = text_sha256(norm_body)
                    cp = self.checkpoint_store.load()
                    start_offset = 0
                    draft_id = ""
                    heal_failures = {"count": 0}

                    try:
                        draft_opened = False
                        action, offset, trim_n, reason = ("fresh", 0, 0, "")

                        has_cp_for_job = (
                            cp is not None
                            and cp.book_id == str(book_id)
                            and cp.volume == str(volume)
                            and cp.file == str(job.file)
                            and bool((cp.draft_id or "").strip())
                        )
                        if has_cp_for_job and cp is not None:
                            if await self.driver.open_draft(book_id, cp.draft_id):
                                draft_opened = True
                                draft_id = cp.draft_id
                                editor_body = await self.driver.read_body()
                                if cp.text_sha256 != body_sha:
                                    action, offset, reason = evaluate_resume(
                                        cp, book_id=book_id, volume=volume, file_name=job.file,
                                        target_body=norm_body, editor_body=editor_body,
                                    )
                                else:
                                    action, offset, trim_n, reason = evaluate_draft_content(
                                        norm_body, editor_body,
                                        max_tail_trim=_MAX_LOCAL_HEAL_CHARS,
                                    )

                        if not draft_opened and hasattr(self.driver, "list_drafts"):
                            online_drafts = await self.driver.list_drafts(book_id)
                            matched_draft = find_matching_draft(job, online_drafts)
                            if matched_draft is not None and await self.driver.open_draft(book_id, matched_draft.chapter_id):
                                draft_opened = True
                                draft_id = matched_draft.chapter_id
                                editor_body = await self.driver.read_body()
                                action, offset, trim_n, reason = evaluate_draft_content(
                                    norm_body, editor_body,
                                    max_tail_trim=_MAX_LOCAL_HEAL_CHARS,
                                )

                        if draft_opened:
                            if action == "trim_resume":
                                if await self._trim_draft_tail(norm_body[:offset], trim_n):
                                    action = "resume"
                                    reason = f"已自动清理草稿末尾 {trim_n} 字异常残留，从第 {offset} 字继续"
                                else:
                                    action = "conflict"
                                    reason = f"草稿末尾 {trim_n} 字异常残留自动清理失败，拒绝覆盖以免写乱"

                            if action == "conflict":
                                if resume_policy == "discard":
                                    self.checkpoint_store.clear()
                                    draft_id = ""
                                    start_offset = 0
                                    draft_opened = False
                                    action = "fresh"
                                elif resume_policy == "skip":
                                    skipped += 1
                                    if on_batch_progress:
                                        on_batch_progress(idx + 1, total)
                                    continue
                                else:
                                    return BatchResult(
                                        ok=False, status="conflict", success=success, failed=0,
                                        skipped=skipped, total=total,
                                        summary=reason, conflict_detail=reason,
                                        driver_mode=self.driver.driver_mode,
                                    )
                            elif action == "complete":
                                start_offset = offset
                                if mode == "draft":
                                    cur_title = (await self.driver.read_title()).strip()
                                    if cur_title == (job.title or "").strip():
                                        if has_cp_for_job:
                                            self.checkpoint_store.clear()
                                        skipped += 1
                                        _emit("info", f"草稿「{job.title}」已完整存在，跳过重复保存")
                                        if on_batch_progress:
                                            on_batch_progress(idx + 1, total)
                                        continue
                                _emit("info", f"核验「{job.title}」: {reason}")
                            elif action == "resume":
                                start_offset = offset
                                _emit("info", f"续打「{job.title}」: {reason}")
                            else:
                                start_offset = 0

                        if not draft_opened and start_offset == 0 and not draft_id:
                            await self.driver.open_new_chapter(book_id, volume)
                            existing_body = normalize_text(await self.driver.read_body())
                            existing_title = (await self.driver.read_title()).strip()
                            if existing_body or existing_title:
                                raise QidianDriverError(
                                    "新建章节编辑器非空，拒绝直接敲字以免拼接错乱"
                                )

                        await self._type_title_verified(job.title)

                        if start_offset < len(norm_body):
                            await self.driver.focus_body(to_end=(start_offset > 0))
                            typer = HumanTyper(self.driver.cdp, self.typing_cfg)

                            async def _on_para(typed_n, expected_prefix, prog):
                                nonlocal draft_id
                                try:
                                    await self._heal_body_tail(expected_prefix)
                                except QidianDriverError:
                                    heal_failures["count"] += 1
                                    raise
                                if not draft_id and hasattr(self.driver, "current_draft_id"):
                                    try:
                                        cur_did = self.driver.current_draft_id() or ""
                                    except Exception:
                                        cur_did = ""
                                    if cur_did:
                                        draft_id = cur_did
                                cur_cp = QidianCheckpoint(
                                    book_id=str(book_id),
                                    volume=str(volume),
                                    file=str(job.file),
                                    chapter_num=job.chapter_num,
                                    title=job.title,
                                    draft_id=draft_id,
                                    typed_chars=typed_n,
                                    text_sha256=body_sha,
                                    driver_mode=self.driver.driver_mode,
                                    updated_at=datetime.now().isoformat(timespec="seconds"),
                                )
                                self.checkpoint_store.save(cur_cp)

                            t_res = await typer.type_text(
                                norm_body,
                                start_offset=start_offset,
                                is_title=False,
                                is_paused=_paused_now,
                                is_cancelled=_cancelled_now,
                                on_progress=on_typing_progress,
                                on_paragraph_done=_on_para,
                            )

                            if t_res.status == "stopped":
                                saved_id = await self.driver.save_draft()
                                actual_now = normalize_text(await self.driver.read_body())
                                verified_len = len(actual_now) if norm_body.startswith(actual_now) else t_res.typed_chars
                                stop_cp = QidianCheckpoint(
                                    book_id=str(book_id),
                                    volume=str(volume),
                                    file=str(job.file),
                                    chapter_num=job.chapter_num,
                                    title=job.title,
                                    draft_id=saved_id or draft_id,
                                    typed_chars=verified_len,
                                    text_sha256=body_sha,
                                    driver_mode=self.driver.driver_mode,
                                    updated_at=datetime.now().isoformat(timespec="seconds"),
                                )
                                self.checkpoint_store.save(stop_cp)
                                return BatchResult(
                                    ok=True, status="stopped", success=success, failed=0,
                                    skipped=skipped, total=total,
                                    summary=f"已停止并保存草稿（{job.title} 已完成 {verified_len}/{len(norm_body)} 字）",
                                    driver_mode=self.driver.driver_mode,
                                )

                        # 发布前整章终检：100% 一致方允许提交
                        final_title = (await self.driver.read_title()).strip()
                        final_body = normalize_text(await self.driver.read_body())
                        if final_title != (job.title or "").strip():
                            raise QidianDriverError(
                                f"发布前标题校验不一致（读到 {final_title!r}）"
                            )
                        if final_body != norm_body:
                            raise QidianDriverError(
                                f"发布前正文校验不一致（实读 {len(final_body)} 字，应为 {len(norm_body)} 字）"
                            )

                        await self._submit_chapter(book_id, volume, job, mode)
                        self.checkpoint_store.clear()
                        success += 1
                        succeeded_jobs.append(job)
                        if on_batch_progress:
                            on_batch_progress(idx + 1, total)

                    except (QidianCaptchaBlockedError, QidianAuthRequiredError) as e:
                        return BatchResult(
                            ok=False, status="auth_required", success=success, failed=0,
                            skipped=skipped, total=total, summary=str(e),
                            driver_mode=self.driver.driver_mode,
                        )
                    except Exception as e:
                        return self._build_abort_result(
                            status="aborted",
                            success=success,
                            skipped=skipped,
                            total=total,
                            remaining_jobs=chapters[idx:],
                            first_reason=str(e),
                        )

                reconcile_missing = []
                if mode in ("publish", "schedule") and success > 0:
                    online = await self.driver.fetch_chapter_list(book_id, volume)
                    reconcile_missing = reconcile_published_chapters(succeeded_jobs, online)
                    if reconcile_missing:
                        fu.logger.warning(
                            f"⚠ 批末对账发现 {len(reconcile_missing)} 章在平台列表未找到: {reconcile_missing}"
                        )

                summary = f"完成！成功 {success}/{total} 章"
                if skipped > 0:
                    summary += f"，跳过 {skipped} 章"
                if reconcile_missing:
                    summary += f"（⚠ 对账缺失 {len(reconcile_missing)} 章）"
                return BatchResult(
                    ok=(not reconcile_missing),
                    status="completed",
                    success=success,
                    failed=0,
                    skipped=skipped,
                    total=total,
                    reconcile_missing=reconcile_missing,
                    summary=summary,
                    driver_mode=self.driver.driver_mode,
                )
            finally:
                await self.driver.close()
