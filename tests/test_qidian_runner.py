# -*- coding: utf-8 -*-
"""起点全流程批量编排器测试（零真实浏览器，MockDriver + FakeCDP）。"""
import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FAILED = []


def check(label, cond, detail=""):
    print(("  [PASS] " if cond else "  [FAIL] ") + label + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        FAILED.append(label)


from platforms.qidian.checkpoint import CheckpointStore, normalize_text  # noqa: E402
from platforms.qidian.driver_base import (  # noqa: E402
    QidianChapterEntry,
    QidianDriver,
    QidianSubmitEvidence,
)
from platforms.qidian.human_typer import TypingConfig  # noqa: E402
from platforms.qidian.runner import ChapterJob, QidianRunner  # noqa: E402


class FakeSleepInhibitor:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.entered = False
        self.exited = False

    async def __aenter__(self):
        self.entered = True
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.exited = True
        return False


class MockDriverCDP:
    def __init__(self, driver):
        self.driver = driver
        self.composition = ""

    async def send(self, method: str, params: dict | None = None):
        params = params or {}
        if "paste" in method.lower():
            raise AssertionError("禁止 paste")
        if method == "Input.imeSetComposition":
            self.composition = params.get("text", "")
        elif method == "Input.insertText":
            txt = params.get("text", "")
            self.composition = ""
            if self.driver.drop_char_once and txt == self.driver.drop_char_once:
                self.driver.drop_char_once = ""
                return {}
            self.driver.append_char(txt)
        elif method == "Input.dispatchKeyEvent":
            etype = params.get("type", "")
            key = params.get("key", "")
            if etype in ("rawKeyDown", "keyDown"):
                if key == "Enter":
                    self.driver.append_char("\n")
                elif key == "Backspace":
                    self.driver.backspace()
                else:
                    txt = params.get("text")
                    if txt:
                        self.driver.append_char(txt)
        return {}


class MockQidianDriver(QidianDriver):
    def __init__(self):
        self._cdp = MockDriverCDP(self)
        self.logged_in = True
        self.captcha = False
        self.connected = False
        self.closed = False
        self.focus_target = "body"
        self.title = ""
        self.body = ""
        self.dirty_on_new = False
        self.drop_char_once = ""
        self.corrupt_body_on_open = False
        self.inject_pinyin_leak_once = ()
        self.auto_draft_id = ""
        self.swallow_backspace_once = 0
        self.submit_evidence = QidianSubmitEvidence(
            ok=True, api_confirmed=True, state_confirmed=True, chapter_id="c1"
        )
        self.online_entries = []
        self.drafts = {}
        self.publish_calls = 0
        self.draft_counter = 0
        self.save_draft_calls = 0
        self.open_new_calls = 0
        self.opened_draft_ids = []

    @property
    def driver_mode(self) -> str:
        return "web"

    @property
    def cdp(self):
        return self._cdp

    def append_char(self, ch: str):
        if self.focus_target == "title":
            self.title += ch
        else:
            if self.corrupt_body_on_open and len(self.body) > 15:
                self.body = "X" * 30 + self.body
                self.corrupt_body_on_open = False
            if (
                self.inject_pinyin_leak_once
                and self.body.endswith(self.inject_pinyin_leak_once[0])
            ):
                self.body += self.inject_pinyin_leak_once[1]
                self.inject_pinyin_leak_once = ()
            self.body += ch

    def current_draft_id(self) -> str:
        return self.auto_draft_id

    def backspace(self):
        if self.focus_target == "title":
            self.title = self.title[:-1]
        else:
            if self.swallow_backspace_once > 0:
                self.swallow_backspace_once -= 1
                return
            self.body = self.body[:-1]

    async def connect(self) -> None:
        self.connected = True

    async def close(self) -> None:
        self.closed = True

    async def is_alive(self) -> bool:
        return self.connected and not self.closed

    async def check_login(self) -> bool:
        return self.logged_in

    async def has_captcha(self) -> bool:
        return self.captcha

    async def wait_for_manual_auth(self, timeout_s: float = 300.0) -> bool:
        return self.logged_in and not self.captcha

    async def list_books(self) -> list:
        return []

    async def list_volumes(self, book_id: str) -> list:
        return ["正文卷"]

    async def open_new_chapter(self, book_id: str, volume_name: str = "") -> None:
        self.open_new_calls += 1
        self.title = ""
        self.body = "残余旧内容" if self.dirty_on_new else ""

    async def open_draft(self, book_id: str, draft_id: str) -> bool:
        if draft_id not in self.drafts:
            return False
        self.opened_draft_ids.append(draft_id)
        t, b = self.drafts[draft_id]
        self.title = t
        self.body = b
        return True

    async def focus_title(self) -> None:
        self.focus_target = "title"

    async def focus_body(self, to_end: bool = True) -> None:
        self.focus_target = "body"

    async def read_title(self) -> str:
        return self.title

    async def read_body(self) -> str:
        return self.body

    async def read_word_count(self) -> int:
        return len(self.body.replace("\n", ""))

    async def clear_title(self) -> None:
        self.title = ""

    async def clear_body(self) -> None:
        self.body = ""

    async def list_drafts(self, book_id: str) -> list:
        return [
            QidianChapterEntry(chapter_id=did, title=t, status="draft")
            for did, (t, _b) in self.drafts.items()
        ]

    async def save_draft(self) -> str:
        self.save_draft_calls += 1
        self.draft_counter += 1
        did = f"dr_{self.draft_counter}"
        self.drafts[did] = (self.title, self.body)
        return did

    async def publish_now(self) -> QidianSubmitEvidence:
        self.publish_calls += 1
        ev = self.submit_evidence
        if ev.ok and (ev.api_confirmed or ev.state_confirmed):
            self.online_entries.append(
                QidianChapterEntry(chapter_id=f"ch_{self.publish_calls}", title=self.title, status="已发布")
            )
        return ev

    async def schedule_publish(self, publish_dt: str) -> QidianSubmitEvidence:
        return await self.publish_now()

    async def fetch_chapter_list(self, book_id: str, volume_name: str = "") -> list:
        return list(self.online_entries)


JOBS_2 = [
    ChapterJob(file="001_初见.md", chapter_num="1", title="初见", body="第一段夜雨微凉。\n第二段窗外灯火初亮。"),
    ChapterJob(file="002_重逢.md", chapter_num="2", title="重逢", body="久别重逢的街道很安静。\n他们各自点了点头。"),
]


async def run_all():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)

        print("== 测试 1：2 章全流程发布 + 批末对账无遗漏 + 防休眠释放 ==")
        drv1 = MockQidianDriver()
        cp1 = CheckpointStore(tmp_dir / "cp1.json")
        inh_list = []

        def inh_factory(enabled):
            x = FakeSleepInhibitor(enabled)
            inh_list.append(x)
            return x

        runner1 = QidianRunner(
            drv1,
            TypingConfig(wpm_min=90, wpm_max=130, typo_rate=0.02, seed=1, time_scale=0.0),
            checkpoint_store=cp1,
            sleep_inhibitor_factory=inh_factory,
        )
        res1 = await runner1.run_batch(book_id="b1", volume="正文卷", chapters=JOBS_2, mode="publish")
        check("全流程成功且对账无缺失",
              res1.ok and res1.status == "completed" and res1.success == 2 and not res1.reconcile_missing)
        check("发布完成已清空断点", cp1.load() is None)
        check("防休眠正常进入并释放", len(inh_list) == 1 and inh_list[0].entered and inh_list[0].exited)
        check("驱动已连接且正常关闭", drv1.connected and drv1.closed)

        print("== 测试 2：编辑器非空拒绝开敲 ==")
        drv2 = MockQidianDriver()
        drv2.dirty_on_new = True
        runner2 = QidianRunner(
            drv2, TypingConfig(time_scale=0.0), checkpoint_store=CheckpointStore(tmp_dir / "cp2.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res2 = await runner2.run_batch(book_id="b1", volume="正文卷", chapters=JOBS_2, mode="publish")
        check("脏编辑器拒绝开敲并中止", not res2.ok and res2.status == "aborted" and drv2.publish_calls == 0)

        print("== 测试 3：吞字自愈纠偏后精确发布 ==")
        drv3 = MockQidianDriver()
        drv3.drop_char_once = "凉"
        runner3 = QidianRunner(
            drv3, TypingConfig(typo_rate=0.0, seed=2, time_scale=0.0),
            checkpoint_store=CheckpointStore(tmp_dir / "cp3.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res3 = await runner3.run_batch(book_id="b1", volume="正文卷", chapters=[JOBS_2[0]], mode="publish")
        check("吞字被段末回读发现并自动补齐发布",
              res3.ok and res3.success == 1 and normalize_text(drv3.body) == JOBS_2[0].body)

        print("== 测试 4：大段内容损坏无法自愈 -> 拒绝发布 ==")
        drv4 = MockQidianDriver()
        drv4.corrupt_body_on_open = True
        runner4 = QidianRunner(
            drv4, TypingConfig(typo_rate=0.0, seed=3, time_scale=0.0),
            checkpoint_store=CheckpointStore(tmp_dir / "cp4.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res4 = await runner4.run_batch(book_id="b1", volume="正文卷", chapters=[JOBS_2[0]], mode="publish")
        check("严重损坏中止且绝对不调用发布", not res4.ok and drv4.publish_calls == 0)

        print("== 测试 5：防线 1 无确认证据时判失败并立即中止不跳章 ==")
        drv5 = MockQidianDriver()
        drv5.submit_evidence = QidianSubmitEvidence(
            ok=True, api_confirmed=False, state_confirmed=False, message=""
        )
        runner5 = QidianRunner(
            drv5, TypingConfig(typo_rate=0.0, seed=4, time_scale=0.0),
            checkpoint_store=CheckpointStore(tmp_dir / "cp5.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
            max_retries=0,
        )
        res5 = await runner5.run_batch(book_id="b1", volume="正文卷", chapters=JOBS_2, mode="publish")
        check("无确认证据判失败并中止", not res5.ok and res5.status == "aborted" and res5.success == 0)
        check("只尝试第 1 章，绝不跳到第 2 章", drv5.publish_calls == 1 and res5.fail_hint == "1-2")

        print("== 测试 6：防线 2 批末对账发现平台漏章 ==")
        drv6 = MockQidianDriver()

        async def broken_fetch(book_id, volume_name=""):
            return [QidianChapterEntry(chapter_id="c2", title="重逢", status="已发布")]

        drv6.fetch_chapter_list = broken_fetch
        runner6 = QidianRunner(
            drv6, TypingConfig(typo_rate=0.0, seed=5, time_scale=0.0),
            checkpoint_store=CheckpointStore(tmp_dir / "cp6.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res6 = await runner6.run_batch(book_id="b1", volume="正文卷", chapters=JOBS_2, mode="publish")
        check("批末对账报出缺失的第一章", len(res6.reconcile_missing) == 1 and "初见" in res6.reconcile_missing[0])

        print("== 测试 7：停止保存草稿与精确断点续打 ==")
        drv7 = MockQidianDriver()
        cp7 = CheckpointStore(tmp_dir / "cp7.json")
        long_job = ChapterJob(
            file="003_长夜.md", chapter_num="3", title="长夜",
            body="第一段夜雨一直下个不停，窗外的风声也很大。\n第二段他站起身走向桌边，重新点亮台灯。",
        )
        runner7 = QidianRunner(
            drv7, TypingConfig(typo_rate=0.0, seed=6, time_scale=0.0),
            checkpoint_store=cp7,
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )

        def on_tp(p):
            if p.typed_chars >= 18:
                runner7.request_stop()

        res7_stop = await runner7.run_batch(
            book_id="b1", volume="正文卷", chapters=[long_job], mode="publish",
            on_typing_progress=on_tp,
        )
        saved_cp = cp7.load()
        check("停止后保存草稿并写入断点",
              res7_stop.ok and res7_stop.status == "stopped" and saved_cp is not None and 18 <= saved_cp.typed_chars < len(long_job.body))

        runner7b = QidianRunner(
            drv7, TypingConfig(typo_rate=0.0, seed=7, time_scale=0.0),
            checkpoint_store=cp7,
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res7_resume = await runner7b.run_batch(
            book_id="b1", volume="正文卷", chapters=[long_job], mode="publish",
        )
        check("续打后全文 100% 一致并成功发布",
              res7_resume.ok and res7_resume.status == "completed"
              and normalize_text(drv7.body) == long_job.body
              and cp7.load() is None)

        print("== 测试 8：本地原稿变动拒绝盲目续打 ==")
        await runner7.run_batch(
            book_id="b1", volume="正文卷", chapters=[long_job], mode="publish",
            on_typing_progress=lambda p: runner7.request_stop() if p.typed_chars >= 10 else None,
        )
        changed_job = ChapterJob(
            file="003_长夜.md", chapter_num="3", title="长夜",
            body=long_job.body + "被人工改过了",
        )
        res8 = await runner7b.run_batch(
            book_id="b1", volume="正文卷", chapters=[changed_job], mode="publish",
        )
        check("原稿变化返回 conflict 拒绝拼接", res8.status == "conflict" and not res8.ok)

        print("== 测试 9：遇到验证码暂停返回 auth_required ==")
        drv9 = MockQidianDriver()
        drv9.captcha = True
        runner9 = QidianRunner(
            drv9, TypingConfig(time_scale=0.0),
            checkpoint_store=CheckpointStore(tmp_dir / "cp9.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res9 = await runner9.run_batch(book_id="b1", volume="正文卷", chapters=[JOBS_2[0]], mode="publish")
        check("验证码返回 auth_required", res9.status == "auth_required" and not res9.ok)

        print("== 测试 10：失焦拼音残留（bai）自动回退自愈且断点同步记录自动保存草稿 ID ==")
        drv10 = MockQidianDriver()
        drv10.inject_pinyin_leak_once = ("暗账。", "bai")
        drv10.auto_draft_id = "101318668398412295"
        cp10_store = CheckpointStore(tmp_dir / "cp10.json")
        job10 = ChapterJob(
            file="037_第三十七章 招魂纸.md",
            chapter_num="37",
            title="第三十七章 招魂纸",
            body="黑漆暗账。白日里他们光顾着核对前面十七名苦力的去向和银钱账目，又忙着公堂审案与发还工钱，没顾上仔细翻检封底。",
        )
        runner10 = QidianRunner(
            drv10,
            TypingConfig(typo_rate=0.0, seed=10, time_scale=0.0),
            checkpoint_store=cp10_store,
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        seen_cp_draft_id = {"val": ""}

        def on_tp10(p):
            if p.typed_chars >= 25 and not seen_cp_draft_id["val"]:
                snap = cp10_store.load()
                if snap is not None:
                    seen_cp_draft_id["val"] = snap.draft_id

        res10 = await runner10.run_batch(
            book_id="b1", volume="正文卷", chapters=[job10], mode="publish",
            on_typing_progress=on_tp10,
        )
        check("拼音残留自动回删重敲后精准发布",
              res10.ok and res10.success == 1 and normalize_text(drv10.body) == job10.body,
              res10.summary)
        check("段内断点台账同步记录自动保存草稿 ID",
              seen_cp_draft_id["val"] == "101318668398412295",
              repr(seen_cp_draft_id["val"]))

        print("== 测试 11：无本地断点时扫描草稿箱发现同名半成品草稿 -> 续打至一致且不建重名新章 ==")
        drv11 = MockQidianDriver()
        ch11_body = "最后留在桌上的，是那本从私盐仓黑漆铁盒里起获的暗账。白日里他们光顾着核对前面十七名苦力的去向和银钱账目。\n第二段夜色深沉。"
        drv11.drafts["dr_exist_11"] = ("第三十七章 招魂纸", ch11_body[:28])
        job11 = ChapterJob(file="037_第三十七章 招魂纸.md", chapter_num="37", title="第三十七章 招魂纸", body=ch11_body)
        runner11 = QidianRunner(
            drv11, TypingConfig(typo_rate=0.0, seed=11, time_scale=0.0),
            checkpoint_store=CheckpointStore(tmp_dir / "cp11.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res11 = await runner11.run_batch(book_id="b1", volume="正文卷", chapters=[job11], mode="publish")
        check("无断点精确续打并发布成功",
              res11.ok and res11.success == 1 and normalize_text(drv11.body) == ch11_body
              and drv11.opened_draft_ids == ["dr_exist_11"] and drv11.open_new_calls == 0,
              f"{res11.summary}, opened={drv11.opened_draft_ids}, open_new={drv11.open_new_calls}")

        print("== 测试 12：无本地断点时草稿箱已有 100% 一致同名草稿 -> draft跳过 / publish直接发 ==")
        drv12a = MockQidianDriver()
        drv12a.drafts["dr_full_12"] = ("第三十七章 招魂纸", ch11_body)
        runner12a = QidianRunner(
            drv12a, TypingConfig(typo_rate=0.0, seed=12, time_scale=0.0),
            checkpoint_store=CheckpointStore(tmp_dir / "cp12a.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res12a = await runner12a.run_batch(book_id="b1", volume="正文卷", chapters=[job11], mode="draft")
        check("draft模式100%一致同名草稿自动跳过不重复保存",
              res12a.ok and res12a.skipped == 1 and res12a.success == 0 and drv12a.save_draft_calls == 0,
              res12a.summary)

        drv12b = MockQidianDriver()
        drv12b.drafts["dr_full_12"] = ("第三十七章 招魂纸", ch11_body)
        runner12b = QidianRunner(
            drv12b, TypingConfig(typo_rate=0.0, seed=12, time_scale=0.0),
            checkpoint_store=CheckpointStore(tmp_dir / "cp12b.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res12b = await runner12b.run_batch(book_id="b1", volume="正文卷", chapters=[job11], mode="publish")
        check("publish模式100%一致同名草稿直接终检并发布",
              res12b.ok and res12b.success == 1 and res12b.skipped == 0 and drv12b.publish_calls == 1,
              res12b.summary)

        print("== 测试 13：无断点草稿尾部少量脏拼音（17字）自动清理续传；大段分歧则冲突中止 ==")
        drv13 = MockQidianDriver()
        ch13_dirty = "最后留在桌上的，是那本从私盐仓黑漆铁盒里起获的暗账。bai白日里他们光顾着核对qian"
        drv13.drafts["101318668398412295"] = ("第三十七章 招魂纸", ch13_dirty)
        runner13 = QidianRunner(
            drv13, TypingConfig(typo_rate=0.0, seed=13, time_scale=0.0),
            checkpoint_store=CheckpointStore(tmp_dir / "cp13.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res13 = await runner13.run_batch(book_id="b1", volume="正文卷", chapters=[job11], mode="publish")
        check("尾部17字脏残留自动清理并续打至100%一致发布",
              res13.ok and res13.success == 1 and normalize_text(drv13.body) == ch11_body
              and drv13.opened_draft_ids == ["101318668398412295"] and drv13.open_new_calls == 0,
              f"{res13.summary}, opened={drv13.opened_draft_ids}, open_new={drv13.open_new_calls}")

        drv13_bad = MockQidianDriver()
        drv13_bad.drafts["dr_conflict"] = ("第三十七章 招魂纸", "这是一整段与本地原稿毫无关系的重写草稿内容，必须报冲突。")
        runner13_bad = QidianRunner(
            drv13_bad, TypingConfig(typo_rate=0.0, seed=13, time_scale=0.0),
            checkpoint_store=CheckpointStore(tmp_dir / "cp13_bad.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res13_bad = await runner13_bad.run_batch(
            book_id="b1", volume="正文卷", chapters=[job11], mode="publish", resume_policy="ask",
        )
        check("大段内容不一致草稿触发conflict安全中止不覆盖",
              not res13_bad.ok and res13_bad.status == "conflict" and drv13_bad.publish_calls == 0,
              res13_bad.summary)

        print("== 测试 14：纠偏首轮被吞 2 次 Backspace 仍自动重试对齐并精确发布 ==")
        drv14 = MockQidianDriver()
        drv14.inject_pinyin_leak_once = ("暗账。", "xy")
        drv14.swallow_backspace_once = 2
        job14 = ChapterJob(
            file="038_第三十八章 南下的船.md",
            chapter_num="38",
            title="第三十八章 南下的船",
            body="黑漆暗账。白日里他们光顾着核对前面十七名苦力的去向和银钱账目。",
        )
        runner14 = QidianRunner(
            drv14,
            TypingConfig(typo_rate=0.0, seed=14, time_scale=0.0),
            checkpoint_store=CheckpointStore(tmp_dir / "cp14.json"),
            sleep_inhibitor_factory=FakeSleepInhibitor,
        )
        res14 = await runner14.run_batch(
            book_id="b1", volume="正文卷", chapters=[job14], mode="publish",
        )
        check("首轮吞掉2次Backspace仍自动对齐并完成发布",
              res14.ok and res14.success == 1 and normalize_text(drv14.body) == job14.body,
              res14.summary)


asyncio.run(run_all())

if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("全部通过")
