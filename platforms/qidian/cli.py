# -*- coding: utf-8 -*-
"""起点「作家助手」CLI 子命令集与章节装载工具。"""

import asyncio
import json
import re
from pathlib import Path
from typing import Optional

import fanqie_upload as fu
from platforms.qidian.driver_base import (
    QidianAuthRequiredError,
    QidianCaptchaBlockedError,
)
from platforms.qidian.driver_electron import create_qidian_driver
from platforms.qidian.driver_web import qidian_auth_path
from platforms.qidian.human_typer import TypingConfig
from platforms.qidian.probe import cmd_probe, probe_qidian_desktop
from platforms.qidian.runner import ChapterJob, QidianRunner
from platforms.qidian.vocab import normalize_qidian_config


def _filter_qidian_mtime(files: list, parsed: list, after_raw: str, before_raw: str) -> tuple:
    after_ts = fu.parse_time_spec(after_raw) if after_raw else None
    before_ts = fu.parse_time_spec(before_raw) if before_raw else None
    if after_ts is None and before_ts is None:
        return files, parsed
    kept_files, kept_parsed = [], []
    for fp, item in zip(files, parsed):
        try:
            mt = fp.stat().st_mtime
        except (OSError, OverflowError, ValueError):
            fu.logger.warning(f"  跳过读不到修改时间的文件: {fp.name}")
            continue
        if after_ts is not None and mt < after_ts:
            continue
        if before_ts is not None and mt >= before_ts:
            continue
        kept_files.append(fp)
        kept_parsed.append(item)
    return kept_files, kept_parsed


_QIDIAN_CH_PREFIX_RE = re.compile(r"^(第\s*[\d零一二三四五六七八九十百千万两]+\s*[章回节话])")


def _extract_raw_chapter_prefix(fp: Path, *, volume_files: bool = False) -> str:
    """从单章文件首行标题或文件名提取原始「第X章」前缀，保留汉字/数字原始样式。"""
    if not volume_files:
        try:
            text = fp.read_text(encoding="utf-8-sig").strip()
        except UnicodeDecodeError:
            text = fp.read_text(encoding="gbk", errors="replace").strip()
        except OSError:
            text = ""
        if text:
            first = text.split("\n", 1)[0].strip()
            first = re.sub(r"^#{1,6}\s+", "", first).strip()
            m = _QIDIAN_CH_PREFIX_RE.match(first)
            if m:
                return m.group(1).strip()

    stem = re.sub(r"^\d+[_\-\s.]*", "", fp.stem.strip())
    m_stem = _QIDIAN_CH_PREFIX_RE.match(stem)
    if m_stem:
        return m_stem.group(1).strip()
    return ""


def format_qidian_title(
    fp: Path,
    chapter_num: Optional[str],
    title: str,
    *,
    volume_files: bool = False,
) -> str:
    """起点只有一个单框 #inputTitle（要求含「第X章 章节名」），还原被番茄通用解析器剥掉的章号前缀。"""
    clean_title = (title or "").strip()
    if _QIDIAN_CH_PREFIX_RE.match(clean_title):
        return clean_title

    prefix = _extract_raw_chapter_prefix(fp, volume_files=volume_files)
    if not prefix and chapter_num is not None and str(chapter_num).strip():
        prefix = f"第{str(chapter_num).strip()}章"

    if not prefix:
        return clean_title
    if not clean_title or clean_title == prefix:
        return prefix
    return f"{prefix} {clean_title}"


def load_qidian_chapters(
    directory: Path,
    *,
    volume_files: bool = False,
    volume_name: str = "",
    unique_titles: bool = False,
    chapters_spec: str = "",
    modified_after: str = "",
    modified_before: str = "",
) -> tuple:
    """复用核心解析器装载本地章节，返回 (list[ChapterJob], list[str] problems)。"""
    d = Path(directory)
    files = fu.get_md_files(d)
    problems: list = []

    if volume_files:
        vols, problems = fu.parse_volume_files(files)
        target_vol = (volume_name or "").strip()
        flat_files, flat_parsed = [], []
        for v in vols:
            if target_vol and v["name"] != target_vol:
                continue
            for item in v["items"]:
                flat_files.append(Path(v["path"]))
                flat_parsed.append(item)
        files, parsed = flat_files, flat_parsed
    else:
        files, parsed = fu.parse_md_files(files)

    files, parsed = _filter_qidian_mtime(files, parsed, modified_after, modified_before)

    if unique_titles and parsed:
        parsed = fu.deduplicate_titles(parsed)

    if chapters_spec and parsed:
        idxs = list(range(len(parsed)))
        kept_idxs, _ = fu.filter_by_chapter_spec(idxs, chapters_spec, key=lambda i: parsed[i][0])
        files = [files[i] for i in kept_idxs]
        parsed = [parsed[i] for i in kept_idxs]

    jobs = []
    for fp, (cnum, title, content) in zip(files, parsed):
        cnum_str = str(cnum) if cnum is not None else None
        jobs.append(
            ChapterJob(
                file=fp.name,
                chapter_num=cnum_str,
                title=format_qidian_title(fp, cnum_str, title, volume_files=volume_files),
                body=fu._prepare_body(content),
            )
        )
    return jobs, problems


def attach_qidian_schedule(
    jobs: list,
    *,
    schedule_date: str,
    times: str,
    per_day: int,
) -> list:
    """复用核心排期算法为每章填充 schedule_dt ('YYYY-MM-DD HH:MM')。"""
    if not jobs:
        return jobs
    valid_times = fu.validate_times(times or "08:00")
    time_str = ",".join(valid_times) if valid_times else "08:00"
    slots = fu.compute_schedule(len(jobs), schedule_date, time_str, max(1, int(per_day or 1)))
    for job, (d_str, t_str) in zip(jobs, slots):
        job.schedule_dt = f"{d_str} {t_str}"
    return jobs


def _resolve_qidian_account(args) -> str:
    acc = (getattr(args, "account", "") or "").strip()
    if acc:
        return acc
    if fu.GUI_STATE_FILE.exists():
        try:
            data = json.loads(fu.GUI_STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                saved = str(data.get("qidian_account") or "").strip()
                if saved and qidian_auth_path(saved).exists():
                    fu.logger.info(f"使用已保存起点账号: {saved}")
                    return saved
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    return ""


async def _resolve_qidian_driver(args, *, force_headed: bool = False):
    raw_cfg = fu.load_config()
    qcfg = normalize_qidian_config(raw_cfg.get("qidian"))
    if getattr(args, "driver", None):
        qcfg["driver"] = args.driver
    if getattr(args, "app_path", None):
        qcfg["app_path"] = args.app_path
    if getattr(args, "port", None):
        qcfg["cdp_port"] = int(args.port)
    if force_headed:
        qcfg["headless"] = False
    elif getattr(args, "headless", False):
        qcfg["headless"] = True

    probe_report = None
    if qcfg["driver"] == "auto":
        probe_report = await probe_qidian_desktop(
            app_path=qcfg["app_path"],
            port=qcfg["cdp_port"],
            timeout_s=4.0,
        )
        fu.logger.info(f"起点驱动探测结论: {probe_report.get('recommended_driver')} ({probe_report.get('reason')})")

    account = _resolve_qidian_account(args)
    return qcfg, create_qidian_driver(qcfg, account=account, probe_report=probe_report)


async def cmd_login(args) -> int:
    """打开起点桌面端或网页版，等待用户人工完成登录并保存会话。"""
    _qcfg, driver = await _resolve_qidian_driver(args, force_headed=True)
    await driver.connect()
    try:
        if await driver.check_login() and not await driver.has_captcha():
            print("当前已是起点已登录状态，正在刷新保存会话...")
        else:
            ok = await driver.wait_for_manual_auth(timeout_s=300.0)
            if not ok:
                print("等待登录超时，请重试。")
                return 1
        if hasattr(driver, "save_auth"):
            await driver.save_auth()
        print("起点登录会话已保存。")
        return 0
    finally:
        await driver.close()


async def cmd_books(args) -> int:
    """列出起点账号下的作品与分卷。"""
    _qcfg, driver = await _resolve_qidian_driver(args)
    await driver.connect()
    try:
        try:
            books = await driver.list_books()
        except (QidianAuthRequiredError, QidianCaptchaBlockedError) as e:
            print(f"{e}，请先运行: python fanqie_upload.py qidian login")
            return 1
        if not books:
            print("未读取到作品列表（如刚登录请重试或手动确认作品管理页）。")
            return 0
        for b in books:
            st = f"  [{b.status}]" if b.status else ""
            print(f"- {b.name}  (book_id={b.book_id}){st}")
        return 0
    finally:
        await driver.close()


async def cmd_upload(args) -> int:
    """读取章节文件并按人类真实手速逐字敲入起点编辑器后发布/存草稿。"""
    jobs, problems = load_qidian_chapters(
        args.directory,
        volume_files=bool(getattr(args, "volume_files", False)),
        volume_name=getattr(args, "volume", "") or "",
        unique_titles=bool(getattr(args, "unique_titles", False)),
        chapters_spec=getattr(args, "chapters", "") or "",
        modified_after=getattr(args, "modified_after", "") or "",
        modified_before=getattr(args, "modified_before", "") or "",
    )
    for prob in problems:
        fu.logger.warning(prob)
    if not jobs:
        print("未找到符合条件的章节文件。")
        return 1

    mode = "draft"
    if getattr(args, "publish", False):
        mode = "publish"
    elif getattr(args, "schedule", None):
        mode = "schedule"
        attach_qidian_schedule(
            jobs,
            schedule_date=args.schedule,
            times=getattr(args, "time", "08:00") or "08:00",
            per_day=getattr(args, "per_day", 1) or 1,
        )

    qcfg, driver = await _resolve_qidian_driver(args)
    wpm_min = getattr(args, "wpm_min", None) or qcfg["wpm_min"]
    wpm_max = getattr(args, "wpm_max", None) or qcfg["wpm_max"]
    typo_rate = qcfg["typo_rate"] if getattr(args, "typo_rate", None) is None else args.typo_rate
    ime_mode = getattr(args, "ime_mode", None) or qcfg["ime_mode"]
    prevent_sleep = False if getattr(args, "no_prevent_sleep", False) else bool(qcfg["prevent_sleep"])

    norm_cfg = normalize_qidian_config(
        {
            **qcfg,
            "wpm_min": wpm_min,
            "wpm_max": wpm_max,
            "typo_rate": typo_rate,
            "ime_mode": ime_mode,
            "prevent_sleep": prevent_sleep,
        }
    )
    typing_cfg = TypingConfig(
        wpm_min=norm_cfg["wpm_min"],
        wpm_max=norm_cfg["wpm_max"],
        typo_rate=norm_cfg["typo_rate"],
        ime_mode=norm_cfg["ime_mode"],
    )

    runner = QidianRunner(
        driver,
        typing_cfg,
        prevent_sleep=norm_cfg["prevent_sleep"],
    )

    last_log_pct = {"val": -1}

    def on_tp(prog):
        if prog.total_chars <= 0:
            return
        pct = int(prog.typed_chars * 100 / prog.total_chars)
        if pct >= last_log_pct["val"] + 10 or prog.typed_chars >= prog.total_chars:
            last_log_pct["val"] = pct
            eta_min = prog.eta_seconds / 60.0
            fu.logger.info(
                f"  输入进度: {prog.typed_chars}/{prog.total_chars} 字 ({pct}%) | "
                f"{prog.live_wpm:.0f} 字/分 | 预计剩余 {eta_min:.1f} 分钟"
            )

    res = await runner.run_batch(
        book_id=args.book_id,
        volume=getattr(args, "volume", "") or "",
        chapters=jobs,
        mode=mode,
        resume_policy=getattr(args, "resume", "ask") or "ask",
        on_typing_progress=on_tp,
    )
    print(res.summary)
    if res.fail_hint:
        print(f"未完成章节号（可直接传给 --chapters）: {res.fail_hint}")
    if res.reconcile_missing:
        print(f"⚠ 批末对账发现缺失章节: {', '.join(res.reconcile_missing)}")
    return 0 if res.ok else 1


def register_qidian_subparser(subparsers):
    """向主 CLI 注册 `qidian` 子命令组，并返回该 parser。"""
    qd = subparsers.add_parser("qidian", help="起点「作家助手」拟人逐字投稿工具")
    qd_sub = qd.add_subparsers(dest="qidian_command")

    qd_probe = qd_sub.add_parser(
        "probe",
        help="探测本机起点「作家助手」桌面端及 --remote-debugging-port 可用性",
    )
    qd_probe.add_argument("--app-path", default="", help="手动指定桌面客户端路径")
    qd_probe.add_argument("--port", type=int, default=9223, help="CDP 调试端口 (默认 9223)")
    qd_probe.add_argument("--timeout", type=float, default=10.0, help="端口等待超时秒数 (默认 10)")
    qd_probe.add_argument("--keep-open", action="store_true", help="探测后不关闭临时拉起的客户端")

    qd_login = qd_sub.add_parser("login", help="登录起点作家助手并保存会话")
    qd_login.add_argument("--driver", choices=("auto", "electron", "web"), default="auto", help="驱动方式")
    qd_login.add_argument("--account", default="", help="命名账号名（可选）")
    qd_login.add_argument("--app-path", default="", help="手动指定桌面客户端路径")
    qd_login.add_argument("--port", type=int, default=9223, help="CDP 调试端口")

    qd_books = qd_sub.add_parser("books", help="列出起点作品及 Book ID")
    qd_books.add_argument("--driver", choices=("auto", "electron", "web"), default="auto", help="驱动方式")
    qd_books.add_argument("--account", default="", help="命名账号名（可选）")
    qd_books.add_argument("--headless", action="store_true", help="无头模式运行")

    qd_up = qd_sub.add_parser("upload", help="模拟真人逐字敲击上传/发布章节到起点")
    qd_up.add_argument("directory", type=Path, help="MD/TXT 章节文件所在目录")
    qd_up.add_argument("--book-id", required=True, help="目标起点作品 ID")
    qd_up.add_argument("--volume", default="", help="目标分卷名（可选）")
    qd_up.add_argument("--publish", action="store_true", help="直接发布 (默认存草稿)")
    qd_up.add_argument("--schedule", metavar="DATE", help="定时发布起始日期 YYYY-MM-DD")
    qd_up.add_argument("--per-day", type=int, default=1, help="每天发布章数 (默认 1)")
    qd_up.add_argument("--time", default="08:00", help="定时发布时间点，逗号分隔")
    qd_up.add_argument("--wpm-min", type=int, default=None, help="每分钟最小输入字数 (默认 60)")
    qd_up.add_argument("--wpm-max", type=int, default=None, help="每分钟最大输入字数 (默认 150)")
    qd_up.add_argument("--typo-rate", type=float, default=None, help="偶发错字回删概率 0~0.08 (默认 0.01)")
    qd_up.add_argument("--ime-mode", choices=("char", "word_mix"), default=None, help="输入法上屏模式")
    qd_up.add_argument("--chapters", default="", help="按章节号筛选，如 1-5 或 10")
    qd_up.add_argument("--modified-after", default="", help="只处理此时间之后修改的文件")
    qd_up.add_argument("--modified-before", default="", help="只处理此时间之前修改的文件")
    qd_up.add_argument("--unique-titles", action="store_true", help="自动对重名标题追加章节号后缀")
    qd_up.add_argument("--volume-files", action="store_true", help="按卷文件模式解析（一文件一卷）")
    qd_up.add_argument(
        "--resume",
        choices=("ask", "discard", "skip"),
        default="ask",
        help="遇到断点冲突时的策略：ask 停下询问 / discard 清空重打 / skip 跳过",
    )
    qd_up.add_argument("--driver", choices=("auto", "electron", "web"), default="auto", help="驱动方式")
    qd_up.add_argument("--account", default="", help="命名账号名（可选）")
    qd_up.add_argument("--headless", action="store_true", help="无头模式运行")
    qd_up.add_argument("--no-prevent-sleep", action="store_true", help="禁用防休眠")
    return qd


def dispatch_qidian_command(args, qd_parser) -> int:
    """分发起点 CLI 子命令并返回退出码。"""
    sub = getattr(args, "qidian_command", None)
    if sub == "probe":
        return asyncio.run(cmd_probe(args))
    if sub == "login":
        return asyncio.run(cmd_login(args))
    if sub == "books":
        return asyncio.run(cmd_books(args))
    if sub == "upload":
        return asyncio.run(cmd_upload(args))
    qd_parser.print_help()
    return 0
