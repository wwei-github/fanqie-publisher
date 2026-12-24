# -*- coding: utf-8 -*-
"""React 前端的 Python 适配层（pywebview 的 js_api 实现）。

## 这层是什么，不是什么

它是**适配器**，不是引擎。职责只有三件：

1. 一个跑 asyncio 循环的后台线程 + ``run_coroutine_threadsafe``
   （对应 ``fanqie_gui.AsyncWorker`` 的角色）。
2. 一个线程安全的事件队列，前端通过 ``poll_events`` 拉取日志/进度。
3. 调用 ``fanqie_upload`` / ``tools/*`` 里**已经存在**的函数，把返回值
   整形为 JSON 基础类型。

**禁止**在这里出现：平台 selector、URL 模板、重试退避、排期/审计/重排
算法、批处理中止判断。这些必须原样来自核心——否则就等于把
``fanqie_gui.py`` 里那段编排逻辑再抄一份，而历史上的每一类 bug 都是
「修了一边漏了另一边」。``tests/test_web_bridge_thin.py`` 守这条。

## 为什么事件是「拉取」而不是「推送」

pywebview 文档明确：暴露给 JS 的方法在独立线程执行、不是线程安全的；
``evaluate_js`` 从工作线程调用的保证没有写明。所以不让 Python 主动 push
到 JS，而是前端定时 ``poll_events(cursor)``。好处：线程安全、刷新页面能
补看历史、测试时不用起 WebView。

## 为什么替换 module 级 ``alert``

``fanqie_upload.alert()`` 用 tkinter messagebox，WebView 里没人看得到，
会静默失效。启动时把它换成推事件到队列的实现——**不改核心源码**，只做
运行时替换。
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

# bridge 在 web/bridge/ 下，仓库根在上两级；与 tools/* 的 sys.path 处理一致。
ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import fanqie_upload as fu  # noqa: E402
import platforms.qidian as qd  # noqa: E402
from platforms.qidian.cli import attach_qidian_schedule, load_qidian_chapters  # noqa: E402

# 事件环形缓冲上限。台账要给刷新页面后补看用，但长任务（remap 可跑两小时）
# 的日志能到几万行；留 5000 条足够覆盖「切回来接着看」，再多只是吃内存。
EVENT_BUFFER_MAX = 5000

# 单次 poll 最多返回的条数，避免页面卡顿时积压的洪峰一次性塞爆 JS 桥。
POLL_BATCH_MAX = 500


class EventBus:
    """线程安全的事件环形缓冲。cursor 是单调递增的序号。

    只追加、不共享可变对象：跨线程读取时每条事件都是已经成型的基础类型，
    调用方拿到的 dict 不会再被这里改动。
    """

    def __init__(self, maxlen: int = EVENT_BUFFER_MAX):
        self._lock = threading.Lock()
        self._items: deque = deque(maxlen=maxlen)
        self._seq = 0
        self._dropped = 0

    def push(self, kind: str, **payload) -> int:
        with self._lock:
            self._seq += 1
            seq = self._seq
            # deque(maxlen) 满时会自动丢最旧的，这里记一下丢了多少，
            # 前端据此知道光标该跳到哪里（否则会永远追不上）。
            if len(self._items) == self._items.maxlen:
                self._dropped += 1
            self._items.append({"seq": seq, "kind": kind, **payload})
            return seq

    def since(self, cursor: int, limit: int = POLL_BATCH_MAX):
        with self._lock:
            oldest = self._items[0]["seq"] if self._items else self._seq + 1
            if cursor < oldest - 1:
                # 光标落后于缓冲起点：告诉前端从最旧的可读处继续，
                # 并说明中间丢了多少（别假装什么都没发生）。
                dropped = self._dropped
                cursor = oldest - 1
            else:
                dropped = 0
            batch = [e for e in self._items if e["seq"] > cursor][:limit]
            next_cursor = batch[-1]["seq"] if batch else cursor
            latest = self._seq
        return {
            "cursor": next_cursor,
            "latest": latest,
            "dropped": dropped,
            "events": batch,
        }

    def tail(self, n: int = 200):
        with self._lock:
            return list(self._items)[-n:]


class LogBridge:
    """把 ``fanqie_upload.logger`` 的日志转成事件推给前端。

    核心各处都在用 logger.info/warning/error 汇报「正在做什么」「哪一章失败」，
    Tk 版用 TextHandler 把它接到日志面板。Web 版接同一根管子，不用改核心。
    """

    def __init__(self, bus: EventBus):
        self.bus = bus

    def attach(self):
        class _Handler(__import__("logging").Handler):
            def emit(_self, record):
                try:
                    self.bus.push(
                        "log",
                        level=record.levelname.lower(),
                        message=record.getMessage(),
                        time=time.strftime("%H:%M:%S"),
                    )
                except Exception:
                    # 日志本身绝不能因为 UI 转发失败而中断任务
                    pass

        h = _Handler()
        h.setLevel(__import__("logging").INFO)
        # 与 CLI 同一格式：不带 asctime，时间由事件里的 time 字段提供，
        # 前端自己排；这样日志面板和事件流用的是同一个时刻。
        h.setFormatter(__import__("logging").Formatter("%(message)s"))
        fu.logger.addHandler(h)


def _jsonable(v):
    """把核心函数的返回值收敛成 JS 桥能过的东西。

    pywebview 只支持基础类型（int/str/dict/list/bool/None）。核心大量返回
    tuple、datetime、Path——tuple 会被 pywebview 当成数组没问题，但
    datetime/Path 必须显式转，否则整个调用会以「无法序列化」失败，而
    错误信息对用户毫无意义。
    """
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, Path):
        return str(v)
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


def _filter_by_mtime(files, parsed, before, after):
    """按文件修改时间筛选，保持 files / parsed 一一对齐。

    为什么必须单独兜住 stat：**云盘同步目录**（Google Drive / OneDrive /
    iCloud 的桌面客户端）里的「仅在线」占位文件，在内容下载到本地之前
    ``stat()`` 会抛 OSError；盘符断开时还会抛 OverflowError / ValueError
    （越界 mtime）。Tk 版 ``_apply_date_filter``（fanqie_gui.py:3339）与
    CLI ``apply_cli_filters.mtime_ok``（fanqie_upload.py:5306）早就都兜了，
    Web 版最初漏了——一个占位文件就能让整次扫描/上传裸崩，而用户看到的是
    「点了没反应」。两个入口行为必须一致，所以照同一口径：告警、跳过、继续。

    2026-12 实测：本机 Google Drive 同步目录里的真实文件 stat/read 均正常，
    没有占位文件；但云盘客户端按需下载的策略随时会造出占位文件，不能赌。
    """
    b = _parse_dt(before) if before else None
    a = _parse_dt(after) if after else None
    kept = []
    skipped = 0
    for p, item in zip(files, parsed):
        try:
            mt = datetime.fromtimestamp(p.stat().st_mtime)
        except (OSError, OverflowError, ValueError):
            skipped += 1
            fu.logger.warning(f"  跳过读不到修改时间的文件: {p.name}")
            continue
        # 边界语义必须与 CLI/GUI 逐字一致（fanqie_gui.py:3337 原注释）：
        # 晚于 = 含边界（>=），早于 = 不含（<）。两边差一分钟，同一份补传
        # 清单换个入口跑就会差一章。
        if a and mt < a:
            continue        # 晚于 a：保留 mt >= a
        if b and mt >= b:
            continue        # 早于 b：保留 mt < b
        kept.append((p, item))
    if skipped:
        fu.logger.warning(f"  共跳过 {skipped} 个读不到修改时间的文件"
                          f"（云盘未下载完 / 权限不足）")
    return [p for p, _ in kept], [it for _, it in kept]


def _read_json_file(path: Path) -> dict:
    """与 fanqie_gui._load_gui_state 同语义：坏文件/非对象一律当空。

    GUI 那边已经踩过「合法 JSON 但非对象（如 []）会让 .get() 抛
    AttributeError」的坑，这里照同样的口径，不另发明一套容错。
    """
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, ValueError, OSError):
        return {}


def _atomic_write_json(path: Path, data) -> None:
    """与 fanqie_gui._atomic_write_json 同语义的原子写。

    这里不再 import GUI（那会把 tkinter 拖进来），但常量仍用核心的
    RENAME_RETRIES / RENAME_BACKOFF_S——Windows 换名被占的重试策略
    只有一份，散成两处迟早对不上。
    """
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        for attempt in range(fu.RENAME_RETRIES):
            try:
                tmp.replace(path)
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


def scan_accounts() -> list[str]:
    """扫描 ``.auth_<name>.json``，返回账号名列表。

    与 fanqie_gui._scan_accounts 同口径：排除 ``.auth_state.json``
    （那是「当前正在用」的副本，不是命名账号），顺手把权限收到 0600。
    """
    names: list[str] = []
    for p in sorted(fu.SCRIPT_DIR.glob(".auth_*.json")):
        fn = p.name
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
        if fn == ".auth_state.json":
            continue
        name = fn[len(".auth_"):-len(".json")]
        if name:
            names.append(name)
    return names


def copy_auth(src: Path, dst: Path) -> None:
    """复制登录状态文件，并保持 0600。

    这是账号切换的核心动作：把命名账号的会话复制成 ``.auth_state.json``，
    随后 create_context 会加载它。GUI 版在 _copy_auth 里做过「别把
    加固过的权限降回 0644」的处理，这里同样。
    """
    data = src.read_bytes()
    tmp = dst.with_name(dst.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        for attempt in range(fu.RENAME_RETRIES):
            try:
                tmp.replace(dst)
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


class Api:
    """暴露给 JS 的对象。每个公开方法都会被 ``window.pywebview.api.<name>`` 调到。

    约定：只做「取参数 → 调核心 → 整形结果」。出现任何业务判断都算越界。
    """

    def __init__(self):
        self.bus = EventBus()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run_loop, name="fanqie-web-loop", daemon=True)
        self._thread.start()
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._job: dict | None = None
        self._window = None
        # 登录是「人机协作」：Python 侧起有头浏览器后等用户操作，前端在用户
        # 点「登录完成」时调 finish_login 把 Event 置上。用 Event 而不是轮询
        # 标志，是因为这个等待发生在 asyncio 工作线程里，阻塞任何东西都不合适。
        self._login = None
        self._login_wait: threading.Event | None = None
        self._login_cancel = False
        self._qidian_runner = None
        self._qidian_login_wait: threading.Event | None = None
        self._qidian_login_done: threading.Event | None = None
        self._qidian_login_cancel = False
        self._qidian_probe_cache: dict | None = None
        LogBridge(self.bus).attach()
        self._patch_alert()

    # ---- 基础设施 -------------------------------------------------------

    def _run_loop(self):
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _patch_alert(self):
        """把核心的 tkinter 弹窗换成事件，避免 WebView 下静默无提示。

        核心在少数「必须让人知道」的地方调用 fu.alert()（如浏览器内核
        安装失败）。Tk 版弹原生窗口；这里弹不出来，所以转成一条 error
        事件让前端弹 Modal。
        """
        def _alert(title, text):
            self.bus.push("alert", title=title, message=text)

        fu.alert = _alert

    def attach_window(self, window):
        """pywebview 建窗口后把句柄交给 Api（目录/保存对话框要用）。"""
        self._window = window

    def _log(self, message: str, level: str = "info"):
        self.bus.push("log", level=level, message=message,
                      time=time.strftime("%H:%M:%S"))

    # ---- 前端轮询 -------------------------------------------------------

    def poll_events(self, cursor: int = 0):
        return self.bus.since(int(cursor or 0))

    # ---- 状态 / 账号 ----------------------------------------------------

    def get_state(self):
        """一次性返回界面初始化需要的全部状态。

        与 Tk 版 _load_config / _load_gui_state / _scan_accounts 三处读的
        是同样的文件，只是打包成一次调用——WebView 里每个 api 调用都是一次
        异步往返，初始化时不该分十次。
        """
        cfg = fu.load_config()
        gui_state = _read_json_file(fu.GUI_STATE_FILE)
        accounts = scan_accounts()
        current = gui_state.get("current_account", "")
        if current and current not in accounts:
            # 账号文件被删/改名了：和 GUI 的 _refresh_auth_status 同口径，
            # 不要拿一个不存在的账号当「已登录」。
            current = ""
        return _jsonable({
            "config": cfg,
            "guiState": gui_state,
            "accounts": accounts,
            "currentAccount": current,
            "loggedIn": fu.AUTH_FILE.exists(),
            "scriptDir": str(fu.SCRIPT_DIR),
            # 词汇表：前端界面上的每一句话都从这里取，TS 里不另写一份中文。
            # 这是 AGENTS.md「同一句话只写一份」在 Web 端的落点——
            # 按钮名、提示、模式清单、区块说明都是同一批常量。
            "vocab": {
                "ghUrl": fu.GH_URL,
                "stepNames": fu.ONBOARD_STEP_NAMES,
                "stepHints": {str(k): v for k, v in fu.STEP_HINTS.items()},
                "btnAudit": fu.BTN_AUDIT,
                "btnFixSched": fu.BTN_FIX_SCHED,
                "btnRemap": fu.BTN_REMAP,
                "btnClean": fu.BTN_CLEAN,
                "tipAudit": fu.TIP_AUDIT,
                "tipFixSched": fu.TIP_FIX_SCHED,
                "tipRemap": fu.TIP_REMAP,
                "tipClean": fu.TIP_CLEAN,
                "bookPlaceholder": fu.BOOK_PLACEHOLDER,
                "loginFirstMsg": fu.LOGIN_FIRST_MSG,
                "pickBookMsg": fu.PICK_BOOK_MSG,
                "pickDirMsg": fu.PICK_DIR_MSG,
                "bookEmptyHint": fu.BOOK_EMPTY_HINT,
                "sectionHelp": fu.SECTION_HELP,
                "auditCleanLine": fu.AUDIT_CLEAN_LINE,
                "failHintPrefix": fu.FAIL_HINT_PREFIX,
            },
            "modeSpec": [[k, list(v)] for k, v in fu.MODE_SPEC.items()],
            "modeLabels": fu.MODE_LABELS,
            "perDayMin": fu.PER_DAY_MIN,
            "perDayMax": fu.PER_DAY_MAX,
            "qidian": self._qidian_state(cfg, gui_state),
        })

    def _qidian_state(self, cfg: dict, gui_state: dict) -> dict:
        qcfg = qd.normalize_qidian_config(cfg.get("qidian"))
        q_accounts = qd.scan_qidian_accounts()
        q_cur = str(gui_state.get("qidian_account", "") or "")
        if q_cur and q_cur not in q_accounts:
            q_cur = ""
        cp = qd.CheckpointStore().load()
        return {
            "config": qcfg,
            "accounts": q_accounts,
            "currentAccount": q_cur,
            "loggedIn": qd.qidian_auth_path(q_cur).exists(),
            "modeSpec": [[k, list(v)] for k, v in qd.QIDIAN_MODE_SPEC],
            "vocab": qd.QIDIAN_VOCAB,
            "checkpoint": cp.to_dict() if cp is not None else None,
        }

    def switch_account(self, name: str):
        """切换账号：复制命名会话为当前会话。"""
        src = fu.SCRIPT_DIR / f".auth_{name}.json"
        if not src.exists():
            return {"ok": False, "error": f"找不到 {src.name}，请重新登录这个账号"}
        try:
            copy_auth(src, fu.AUTH_FILE)
        except Exception as e:
            return {"ok": False, "error": f"无法写入登录状态文件：{e}"}
        state = _read_json_file(fu.GUI_STATE_FILE)
        state["current_account"] = name
        _atomic_write_json(fu.GUI_STATE_FILE, state)
        self._log(f"已切换到账号: {name}")
        return {"ok": True}

    def save_ui_state(self, patch: dict):
        """把界面偏好写回 .gui_state.json（与 Tk 版共用同一份文件）。"""
        state = _read_json_file(fu.GUI_STATE_FILE)
        state.update(patch or {})
        _atomic_write_json(fu.GUI_STATE_FILE, state)
        return {"ok": True}

    def save_config(self, patch: dict):
        """把用户设置写回 config.json（与 Tk 版共用同一份文件）。"""
        cfg = fu.load_config()
        cfg.update(patch or {})
        _atomic_write_json(fu.CONFIG_FILE, cfg)
        return {"ok": True}

    # ---- 目录/文件对话框 -------------------------------------------------

    def pick_directory(self, initial: str = ""):
        """原生目录选择器。

        只能从主线程调——pywebview 的对话框绑定在 window 上，而从工作线程
        直接开会在部分后端上卡死。前端把整条调用放在 await 里，pywebview
        自己会派回 UI 线程处理。

        initial: 从这个目录开始浏览。

        为什么需要它：macOS 的「选择文件夹」对话框默认**隐藏 ~/Library**，
        而 Google Drive / OneDrive 的同步目录就在 ~/Library/CloudStorage/
        下面。用户在对话框里根本进不去那个目录，于是「选不了 Drive」。
        从当前路径起步至少能让已经填过路径的人就近切换；完全没填过的人
        则要靠界面上的路径框直接粘贴（那里现在可编辑）。
        """
        if not self._window:
            return {"ok": False, "path": ""}
        import webview  # 延迟导入：测试环境不装 pywebview 也能 import 本模块
        kw = {"allow_multiple": False}
        init = (initial or "").strip()
        if init and Path(init).is_dir():
            kw["directory"] = init
        try:
            res = self._window.create_file_dialog(
                webview.FileDialog.FOLDER, **kw)
        except TypeError:
            # 某些 pywebview/GUI 后端不接受 directory 参数——退一步再试，
            # 不要因为一个可选参数就让整个选择器用不了。
            res = self._window.create_file_dialog(
                webview.FileDialog.FOLDER, allow_multiple=False)
        except Exception as e:
            return {"ok": False, "path": "", "error": str(e)}
        path = res[0] if res else ""
        return {"ok": bool(path), "path": path}

    def export_log(self):
        if not self._window:
            return {"ok": False}
        import webview
        try:
            res = self._window.create_file_dialog(
                webview.FileDialog.SAVE,
                save_filename=f"fanqie_log_{datetime.now():%Y%m%d_%H%M%S}.txt")
        except Exception as e:
            return {"ok": False, "error": str(e)}
        path = res[0] if isinstance(res, (list, tuple)) and res else (res or "")
        if not path:
            return {"ok": False}
        lines = []
        for e in self.bus.tail(20000):
            if e.get("kind") == "log":
                lines.append(f"[{e.get('time','')}] {e.get('message','')}")
        Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
        return {"ok": True, "path": path}

    # ---- 只读：本地章节 -------------------------------------------------

    def scan_chapters(self, directory: str, opts: dict | None = None):
        """扫描目录并解析章节，返回预览列表（不写任何地方）。

        与 CLI cmd_upload 的 load_local_chapters 同一条路：get_md_files →
        parse_md_files。日期筛选、去重、章号筛选都在这里按 CLI 的参数语义
        应用，但实现全部复用核心函数。
        """
        opts = opts or {}
        d = Path(directory or "")
        if not directory or not d.is_dir():
            return {"ok": False, "error": "目录不存在或不可读"}
        volume_mode = bool((opts or {}).get("volume_files"))
        volume_info = []
        problems = []
        try:
            files = fu.get_md_files(d)
            if volume_mode:
                # 卷模式：每个文件拆成一整卷的多章。保持 (files, parsed) 对齐，
                # 同一卷的章共享同一个文件路径——下游一个分支都不用加。
                vols, problems = fu.parse_volume_files(files)
                flat_files, flat_parsed = [], []
                for v in vols:
                    nums = [int(n) for n, _t, _c in v["items"] if str(n).isdigit()]
                    volume_info.append({
                        "name": v["name"],
                        "file": Path(v["path"]).name,
                        "count": len(v["items"]),
                        "range": [min(nums), max(nums)] if nums else None,
                    })
                    for item in v["items"]:
                        flat_files.append(Path(v["path"]))
                        flat_parsed.append(item)
                files, parsed = flat_files, flat_parsed
            else:
                files, parsed = fu.parse_md_files(files)
        except Exception as e:
            return {"ok": False, "error": str(e)}
        if volume_mode and not files:
            return {"ok": False,
                    "error": "卷文件里没有解析出任何章节。章标题应形如 `# 第101章 标题`。",
                    "problems": problems}

        total_before_filter = len(files)

        # 按修改日期筛选：与 CLI 的 --before/--after 同一语义（文件 mtime）。
        before = opts.get("before")
        after = opts.get("after")
        if before or after:
            files, parsed = _filter_by_mtime(files, parsed, before, after)

        # 自动处理重名：与 CLI 的 --unique-titles 一致（默认不处理）。
        if opts.get("unique_titles"):
            parsed = fu.deduplicate_titles(parsed)

        # 按章节号筛选
        spec = opts.get("chapters") or ""
        if spec:
            idx = list(range(len(parsed)))
            kept_idx = fu.filter_by_chapter_spec(
                idx, spec, key=lambda i: parsed[i][0])
            files = [files[i] for i in kept_idx]
            parsed = [parsed[i] for i in kept_idx]

        rows = []
        total_words = 0
        for i, (num, title, content) in enumerate(parsed):
            wc = len(fu.strip_md_formatting(content))
            total_words += wc
            rows.append({
                "index": i + 1,
                "chapterNum": num,
                "title": title,
                "words": wc,
                "file": files[i].name if i < len(files) else "",
            })

        dup = _dup_titles(parsed)
        return _jsonable({
            "ok": True,
            "files": len(files),
            "total": total_before_filter,
            "words": total_words,
            "rows": rows,
            # 重名要提前说：番茄不允许同名章节，等发到一半被拒就晚了。
            "duplicateTitles": dup,
            # 卷模式额外信息：每卷名称/章数/章号范围，以及解析告警
            # （卷首语并入、重复章号、没有 # 第N章 行……）。
            "volumes": volume_info,
            "problems": problems,
        })

    def volume_update(self, directory: str, book_id: str, volume: str,
                      run: bool = False, verify_content: bool = False,
                      use_ai: bool = False):
        """按卷更新：把本地某卷里有改动的章改写回平台。

        run=False（默认）只出预览，什么都不写。
        run=True 才真的改写——已发布章改写会重新过审、读者可能收到更新，
        所以前端必须二次确认。

        与 volume_sync 的区别：那个永远只读；这个能写。两者共用同一份
        volume_sync_plan 判定，不各写一套「算哪些章要改」。
        """
        job_id = None
        if run:
            with self._lock:
                if self._job and self._job.get("running"):
                    return {"ok": False, "error": "已有任务在运行"}
                self._cancel.clear()
                job_id = int(time.time() * 1000)
                self._job = {"id": job_id, "running": True,
                             "mode": "volume-update"}
        fut = self._submit(self._volume_update_impl(
            directory, book_id, volume, run, verify_content, use_ai))
        if run and job_id is not None:
            fut.add_done_callback(
                lambda f, jid=job_id: self._on_job_done(jid, f))
        # pywebview 的方法本身同步返回 Promise；阻塞的是工作线程，UI 不受影响
        return fut.result()

    async def _volume_update_impl(self, directory, book_id, volume,
                                  run, verify_content, use_ai):
        res = await fu.run_volume_update(
            Path(str(directory or '')).expanduser(), book_id, volume,
            run=bool(run), verify_content=bool(verify_content),
            use_ai=bool(use_ai),
            progress_cb=lambda done, tot: self.bus.push(
                "progress", scope="batch", done=done, total=tot),
            cancel_check=self._cancel.is_set)
        out = _jsonable(res)
        # run=True 时补一条 result：前端「任务结束」去重逻辑靠它复位 running 和
        # 进度、并在有失败时给出补传章号。没有这条的话，改写失败后界面一直
        # 显示进行中（cancel_run 还能点，后端却说没有任务）。
        if run:
            self.bus.push("result", jobId=None, **out)
        return out

    def volume_sync(self, directory: str, book_id: str, verify_content: bool = False):
        """卷文件 ↔ 平台章节的差异预览。**只读**，不改平台、不改台账。

        默认只比标题：章节列表接口没有正文字段，逐字比要一章一章打开编辑页。
        本地台账把「上次同步时的指纹」记下来，于是文件没变的章连标题都不用比
        ——这正是「减少多余核对」的落点。
        """
        return _call_async(
            self, self._volume_sync_impl(directory, book_id, verify_content))

    async def _volume_sync_impl(self, directory, book_id, verify_content):
        d = Path(directory or "")
        if not directory or not d.is_dir():
            return {"ok": False, "error": "目录不存在或不可读"}
        files = fu.get_md_files(d)
        if not files:
            return {"ok": False, "error": "目录中没有 .md/.txt 文件"}
        volumes, problems = fu.parse_volume_files(files)
        if not volumes:
            return {"ok": False,
                    "error": "没有可用的卷文件。章标题应形如 `# 第101章 标题`。",
                    "problems": problems}
        if not fu.AUTH_FILE.exists():
            return {"ok": False, "error": "尚未登录，请先点「登录 / 新建」"}

        async with fu.async_playwright() as p:
            browser, context = await fu.create_context(p, headless=True)
            page = await context.new_page()
            try:
                url = fu.CHAPTER_MANAGE_URL_TPL.format(book_id=book_id)
                if not await fu.goto_with_login_retry(page, url):
                    return {"ok": False, "sessionExpired": True,
                            "error": "被重定向到登录页，请重新登录"}
                items, _sig, _vols = await fu.fetch_chapter_items(page, book_id)
                await fu.save_auth(context)
            finally:
                await fu.close_browser_safely(browser)

        plan = fu.volume_sync_plan(
            volumes, items, fu.load_sync_ledger(), book_id,
            verify_content=bool(verify_content), platform_volumes=_vols)
        # 前端只拿章号+标题，不拿 content（体积大且没意义）
        slim = {"volumes": [], "online_only": plan["online_only"],
                "platformVolumes": plan.get("platform_volumes") or [],
                "totals": plan["totals"]}
        for v in plan["volumes"]:
            slim["volumes"].append({
                "name": v["name"], "file": v["file"], "skipped": v["skipped"],
                "existsInPlatform": v["exists_in_platform"],
                "range": v["range"],
                "new": [{"num": e["num"], "title": e["title"]} for e in v["new"]],
                "changed": [{"num": e["num"], "title": e["title"]}
                            for e in v["changed"]],
                "unknown": [{"num": e["num"], "title": e["title"]}
                            for e in v["unknown"]],
                "sameCount": len(v["same"]),
            })
        return _jsonable({"ok": True, "plan": slim, "problems": problems})

    # ---- 排期 -----------------------------------------------------------

    def preview_schedule(self, count: int, start_date: str,
                         pub_time: str, per_day: int):
        """排期预览。算不出来（日期/时间非法）就明说，不返回一个空表。"""
        try:
            start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        except ValueError:
            return {"ok": False, "error": "请输入正确的日期: YYYY-MM-DD"}
        times = fu.validate_times(pub_time or "")
        if not times:
            return {"ok": False,
                    "error": "请输入有效的发布时间 (HH:MM)，多个用逗号分隔"}
        schedule = fu.compute_schedule(
            int(count), start_date, pub_time, max(1, int(per_day)))
        return _jsonable({
            "ok": True,
            "start": schedule[0][0] if schedule else start_date,
            "end": schedule[-1][0] if schedule else start_date,
            "slots": [[d, t] for d, t in schedule],
            "inPast": start_dt.date() < datetime.now().date(),
        })

    # ---- 只读：平台 -----------------------------------------------------

    def refresh_books(self):
        """拉取作品列表。

        与 cmd_books / GUI _on_refresh_books 同一条路：goto + wait_book_list_ready
        + BOOKS_JS。返回结构化结果而不是打日志，让前端能渲染。
        """
        return _call_async(self, self._refresh_books_impl())

    async def _refresh_books_impl(self):
        if not fu.AUTH_FILE.exists():
            return {"ok": False, "error": "尚未登录，请先点「登录 / 新建」"}
        async with fu.async_playwright() as p:
            browser, context = await fu.create_context(p, headless=True)
            page = await context.new_page()
            try:
                if not await fu.goto_with_login_retry(
                        page, fu.BOOK_MANAGE_URL, wait_until="domcontentloaded"):
                    return {"ok": False, "error": "登录状态已失效，请重新登录",
                            "sessionExpired": True}
                ready, state = await fu.wait_book_list_ready(page)
                books = await page.evaluate(fu.BOOKS_JS)
                if not books:
                    diag = fu.describe_book_page(state, books)
                    return {"ok": False,
                            "error": "没有读到作品列表" if ready else "页面未在 15 秒内加载完",
                            "diagnostic": diag}
                await fu.save_auth(context)
                return {"ok": True, "books": books}
            finally:
                await fu.close_browser_safely(browser)

    def fetch_platform_chapters(self, book_id: str,
                                volume: str | None = None,
                                all_volumes: bool = False):
        """拉平台章节列表（只读）。

        合并所有卷时要给每卷的 pos 加上前面各卷的章数偏移——接口返回的
        index 是**卷内**位置，多卷书每卷都从 1 开始。这段偏移换算 GUI 在
        _fetch_platform_chapters_for_edit 里做过，代价是跨卷的先后关系
        全错，所以必须原样照搬，不能图省事直接拼接。
        """
        return _call_async(
            self, self._fetch_chapters_impl(book_id, volume, all_volumes))

    async def _fetch_chapters_impl(self, book_id, volume, all_volumes):
        if not fu.AUTH_FILE.exists():
            return {"ok": False, "error": "尚未登录，请先点「登录 / 新建」"}
        async with fu.async_playwright() as p:
            browser, context = await fu.create_context(p, headless=True)
            page = await context.new_page()
            try:
                url = fu.CHAPTER_MANAGE_URL_TPL.format(book_id=book_id)
                if not await fu.goto_with_login_retry(page, url):
                    return {"ok": False, "error": "被重定向到登录页，请重新登录",
                            "sessionExpired": True}
                await fu.settle_page(page)
                vol_info = await fu.detect_volumes(page)
                has_vols = vol_info.get("hasVolumes")
                vol_list = vol_info.get("volumes", [])

                def on_progress(done, total, n):
                    self.bus.push("progress", scope="fetch",
                                  done=done, total=total, count=n)

                if all_volumes and has_vols and vol_list:
                    merged = []
                    for vol in vol_list:
                        name = vol["text"] if isinstance(vol, dict) else vol
                        await fu.select_volume(page, name)
                        chs = await fu.extract_chapters_from_page(
                            page, book_id, on_progress=on_progress)
                        offset = len(merged)
                        for c in chs:
                            pos = c.get("pos")
                            if isinstance(pos, int) and not isinstance(pos, bool):
                                c["pos"] = pos + offset
                        merged.extend(chs)
                    chapters = merged
                else:
                    if volume and has_vols:
                        await fu.select_volume(page, volume)
                    chapters = await fu.extract_chapters_from_page(
                        page, book_id, on_progress=on_progress)

                await fu.save_auth(context)
                return {"ok": True, "chapters": chapters,
                        "volumes": vol_list, "hasVolumes": bool(has_vols)}
            finally:
                await fu.close_browser_safely(browser)

    def run_audit(self, book_id: str, volume: str | None = None,
                  all_volumes: bool = False, schedule_pub_time: str = "",
                  schedule_per_day: int = 0):
        """缺口体检（只读）。

        报告文本由核心的 AUDIT_* / review_* 常量和函数生成，这里只负责
        取数据、算分段、把「该显示哪些行」整理成结构。**前端的每一句话
        必须来自这里的字段**，不能在 TS 里另写一份中文。
        """
        return _call_async(
            self, self._audit_impl(book_id, volume, all_volumes,
                                   schedule_pub_time, schedule_per_day))

    async def _audit_impl(self, book_id, volume, all_volumes,
                          schedule_pub_time, schedule_per_day):
        if not fu.AUTH_FILE.exists():
            return {"ok": False, "error": "尚未登录，请先点「登录 / 新建」"}
        async with fu.async_playwright() as p:
            browser, context = await fu.create_context(p, headless=True)
            page = await context.new_page()
            try:
                url = fu.CHAPTER_MANAGE_URL_TPL.format(book_id=book_id)
                if not await fu.goto_with_login_retry(page, url):
                    return {"ok": False, "error": "被重定向到登录页，请重新登录",
                            "sessionExpired": True}
                await fu.settle_page(page)
                vol_info = await fu.detect_volumes(page)
                vol_list = vol_info.get("volumes", [])
                has_vols = vol_info.get("hasVolumes")

                if all_volumes and has_vols and vol_list:
                    merged = []
                    for vol in vol_list:
                        name = vol["text"] if isinstance(vol, dict) else vol
                        await fu.select_volume(page, name)
                        chs = await fu.extract_chapters_from_page(page, book_id)
                        offset = len(merged)
                        for c in chs:
                            pos = c.get("pos")
                            if isinstance(pos, int) and not isinstance(pos, bool):
                                c["pos"] = pos + offset
                        merged.extend(chs)
                    chapters = merged
                else:
                    if volume and has_vols:
                        await fu.select_volume(page, volume)
                    chapters = await fu.extract_chapters_from_page(page, book_id)

                items = fu.rows_to_items(chapters)
                rep = fu.audit_chapter_positions(items)
                counts = fu.audit_position_counts(rep)

                # 报告分两件事，必须分开：哪些章需要改写（位置≠章号），
                # 以及读者视角的断点（第一个逆序位置）。混在一起会把
                # 「被整体挤到后面、位置其实正确」的几百章报成假错。
                blk = fu.find_review_block(items)
                lines = []
                if counts.get("misplaced_pub"):
                    lines.append(f"已公开段有 {counts['misplaced_pub']} 章位置错位")
                for seg_line in fu.review_status_lines(rep):
                    lines.append(seg_line)

                sched_lines = []
                if schedule_pub_time:
                    sched_rep = fu.schedule_order_conflicts(
                        items, new_slots=None)
                    sched_lines = fu.schedule_order_lines(sched_rep)

                await fu.save_auth(context)
                return _jsonable({
                    "ok": True,
                    "counts": counts,
                    "cleanLine": fu.AUDIT_CLEAN_LINE if not lines else "",
                    "lines": lines,
                    "reviewBlock": {
                        "headline": fu.review_block_headline(blk),
                        "where": fu.review_block_where(blk),
                        "neverPasses": fu.review_block_never_passes(blk),
                    } if blk else None,
                    "scheduleLines": sched_lines,
                    "chapters": chapters,
                })
            finally:
                await fu.close_browser_safely(browser)

    # ---- 登录 -----------------------------------------------------------

    def start_login(self, name: str):
        """打开有头浏览器让用户登录，登录完成后「保存会话」才落盘。

        与 Tk 版 _on_login 同一个流程：有头浏览器 → 等用户操作 → save_auth
        → 复制成命名账号文件。**不能无头**：要人扫码/输密码。
        """
        with self._lock:
            if self._job and self._job.get("running"):
                return {"ok": False, "error": "已有任务在运行，等它结束再登录"}
            if self._login and not self._login.done():
                return {"ok": False, "error": "登录已在进行中"}
        name = (name or "").strip()
        if not name:
            return {"ok": False, "error": "请先填写本地账号名称（只用来区分账号）"}
        if re.search(r'[\\/:*?"<>|]', name) or name.lower() == "state":
            return {"ok": False, "error": "账号名不能含 \\ / : * ? \" < > |，也不能叫 state"}
        self._login = self._submit(self._login_impl(name))
        return {"ok": True}

    async def _login_impl(self, name: str):
        async with fu.async_playwright() as p:
            browser, context = await fu.create_context(p, headless=False)
            page = await context.new_page()
            try:
                await page.goto(fu.ZONE_URL, wait_until="domcontentloaded")
                self.bus.push("state", step="login",
                              message="浏览器已打开，请在其中登录番茄账号")
                # 等用户点「我已登录」。不用 Event 等主线程，因为这里是工作线程；
                # 前端轮询 finish_login 时把标志置上。
                with self._lock:
                    self._login_wait = threading.Event()
                    wait = self._login_wait
                    self._login_cancel = False
                while not wait.wait(0.4):
                    with self._lock:
                        if self._login_cancel:
                            self.bus.push("state", step="login", message="已取消登录")
                            return {"ok": False, "cancelled": True}
                if not fu.AUTH_FILE.parent.exists():
                    return {"ok": False, "error": "状态目录不可写"}
                ok = await fu.save_auth(context)
                if not ok:
                    return {"ok": False,
                            "error": "保存登录状态失败：可能提前关了浏览器，或状态文件被占用"}
                named = fu.SCRIPT_DIR / f".auth_{name}.json"
                copy_auth(fu.AUTH_FILE, named)
                state = _read_json_file(fu.GUI_STATE_FILE)
                state["current_account"] = name
                _atomic_write_json(fu.GUI_STATE_FILE, state)
                self.bus.push("state", step="login", message="登录已保存",
                              account=name)
                return {"ok": True, "account": name}
            finally:
                await fu.close_browser_safely(browser)

    def finish_login(self):
        """前端点「登录完成，保存会话」时调用。"""
        with self._lock:
            wait = getattr(self, "_login_wait", None)
        if not wait:
            return {"ok": False, "error": "没有进行中的登录"}
        wait.set()
        return {"ok": True}

    def cancel_login(self):
        with self._lock:
            self._login_cancel = True
            wait = getattr(self, "_login_wait", None)
        if wait:
            wait.set()
        return {"ok": True}

    # ---- 写入：修复排期 / 重排 / 清草稿 -------------------------------

    def plan_fix_schedule(self, book_id: str, pub_time: str, per_day: int):
        """修复排期：只读预览，返回要改哪些章的方案。

        与 Tk 版 _on_fix_schedule 一致：先算 repair plan 给用户看，确认后才
        真改。改的是发布时间，不动位置、章号、正文。
        """
        return _call_async(self, self._plan_fix_impl(book_id, pub_time, per_day))

    async def _plan_fix_impl(self, book_id, pub_time, per_day):
        items, err = await self._fetch_items(book_id)
        if err:
            return {"ok": False, "error": err}
        plan = fu.schedule_repair_plan(items, pub_time=pub_time, per_day=per_day)
        return _jsonable({"ok": True, "plan": plan})

    async def _fetch_items(self, book_id):
        """内部取平台章节（items 形态，位置已按全书连续）。"""
        if not fu.AUTH_FILE.exists():
            return None, "尚未登录，请先点「登录 / 新建」"
        async with fu.async_playwright() as p:
            browser, context = await fu.create_context(p, headless=True)
            page = await context.new_page()
            try:
                url = fu.CHAPTER_MANAGE_URL_TPL.format(book_id=book_id)
                if not await fu.goto_with_login_retry(page, url):
                    return None, "被重定向到登录页，请重新登录"
                items, _sig, _vols = await fu.fetch_chapter_items(page, book_id)
                await fu.save_auth(context)
                return items, None
            finally:
                await fu.close_browser_safely(browser)

    def apply_fix_schedule(self, book_id: str, plan: list, volume: str = ""):
        """按预览出的方案真改排期。"""
        with self._lock:
            if self._job and self._job.get("running"):
                return {"ok": False, "error": "已有任务在运行"}
            self._cancel.clear()
            job_id = int(time.time() * 1000)
            self._job = {"id": job_id, "running": True, "mode": "fix"}
        fut = self._submit(self._apply_fix_impl(job_id, book_id, plan, volume))
        fut.add_done_callback(lambda f: self._on_job_done(job_id, f))
        return {"ok": True, "jobId": job_id}

    async def _apply_fix_impl(self, job_id, book_id, plan, volume):
        try:
            # plan 已经是 schedule_map 形态：{item_id 或位置: [日期, 时间]}。
            # 交给核心的 reschedule_on_manage_page，重试/翻页/收尾都在里面。
            smap = {str(k): tuple(v) for k, v in plan}
            async with fu.async_playwright() as p:
                browser, context = await fu.create_context(p, headless=True)
                page = await context.new_page()
                try:
                    success, failed = await fu.reschedule_on_manage_page(
                        page, book_id, smap,
                        max_retries=fu.load_config().get("max_retries", 2),
                        delay=1, cancel_check=self._cancel.is_set,
                        progress_cb=lambda d, t: self.bus.push(
                            "progress", scope="batch", done=d, total=t),
                        volume_text=volume or "")
                    await fu.save_auth(context)
                    result = {"ok": True, "success": success, "failed": failed,
                              "summary": fu.batch_summary_line(success, failed)}
                finally:
                    await fu.close_browser_safely(browser)
        except Exception as e:
            result = {"ok": False, "error": str(e)}
        self.bus.push("result", jobId=job_id, **result)
        return result

    def run_remap(self, params: dict):
        """章节重排：走工具模块，参数与 CLI 的 remap 子命令一致。

        两段式（预览 → 真改）由前端负责：只有 run=False 的预览结果被用户
        确认后，才会再以 run=True 调一次。核心里的默认值不变——不改就不写。
        """
        with self._lock:
            if self._job and self._job.get("running"):
                return {"ok": False, "error": "已有任务在运行"}
            self._cancel.clear()
            job_id = int(time.time() * 1000)
            self._job = {"id": job_id, "running": True, "mode": "remap"}
        fut = self._submit(self._remap_impl(job_id, params))
        fut.add_done_callback(lambda f: self._on_job_done(job_id, f))
        return {"ok": True, "jobId": job_id}

    async def _remap_impl(self, job_id, params):
        from types import SimpleNamespace
        mod = fu._load_tool_module("remap")
        cfg = fu.load_config()
        args = SimpleNamespace(
            book_id=params.get("bookId"),
            content_dir=params.get("directory") or cfg.get("chapters_dir"),
            headless=True,
            run=bool(params.get("run")),
            audit=bool(params.get("audit")),
            only=params.get("only"),
            range=params.get("range") or None,
            limit=params.get("limit"),
            include_published=bool(params.get("includePublished")),
            buffer_chapter=params.get("bufferChapter") or None,
            buffer_file=params.get("bufferFile") or None,
            no_buffer=bool(params.get("noBuffer")),
            safety_minutes=mod.SAFETY_MINUTES,
            use_ai=bool(params.get("useAi")),
            show_browser=False,
            daily=False,
            self_check=False,
        )
        try:
            attn = await mod.main_async(args)
            result = {"ok": True, "needsAttention": bool(attn)}
        except SystemExit as e:
            # 工具用 exit code 表达「需要人工处理」，不是崩溃
            result = {"ok": True, "needsAttention": e.code == fu.EXIT_NEEDS_ATTENTION}
        except Exception as e:
            result = {"ok": False, "error": str(e)}
        self.bus.push("result", jobId=job_id, **result)
        return result

    def survey_drafts(self, book_id: str):
        """清草稿箱：先做安全检查（每条草稿在本地都要有对应文件）。"""
        return _call_async(self, self._survey_drafts_impl(book_id))

    async def _survey_drafts_impl(self, book_id):
        async with fu.async_playwright() as p:
            browser, context = await fu.create_context(p, headless=True)
            page = await context.new_page()
            try:
                url = fu.CHAPTER_MANAGE_URL_TPL.format(book_id=book_id)
                if not await fu.goto_with_login_retry(page, url):
                    return {"ok": False, "error": "被重定向到登录页，请重新登录"}
                drafts = await fu.fetch_draft_list(page, book_id)
                await fu.save_auth(context)
                return _jsonable({"ok": True, "drafts": drafts,
                                  "count": len(drafts)})
            finally:
                await fu.close_browser_safely(browser)

    def run_clean_drafts(self, params: dict):
        with self._lock:
            if self._job and self._job.get("running"):
                return {"ok": False, "error": "已有任务在运行"}
            self._cancel.clear()
            job_id = int(time.time() * 1000)
            self._job = {"id": job_id, "running": True, "mode": "clean"}
        fut = self._submit(self._clean_impl(job_id, params))
        fut.add_done_callback(lambda f: self._on_job_done(job_id, f))
        return {"ok": True, "jobId": job_id}

    async def _clean_impl(self, job_id, params):
        from types import SimpleNamespace
        mod = fu._load_tool_module("clean_drafts")
        cfg = fu.load_config()
        args = SimpleNamespace(
            book_id=params.get("bookId"),
            content_dir=params.get("directory") or cfg.get("chapters_dir"),
            headless=True,
            run=True,
            limit=params.get("limit"),
            force=bool(params.get("force")),
            self_check=False,
        )
        try:
            attn = await mod.main_async(args)
            result = {"ok": True, "needsAttention": bool(attn)}
        except SystemExit as e:
            result = {"ok": True, "needsAttention": e.code == fu.EXIT_NEEDS_ATTENTION}
        except Exception as e:
            result = {"ok": False, "error": str(e)}
        self.bus.push("result", jobId=job_id, **result)
        return result

    # ---- 写入：批次 -----------------------------------------------------

    def start_run(self, params: dict):
        """启动一次发布/草稿/修改/改排期。

        参数收集在这里做，「怎么跑」全部交给核心执行器。**中止策略、
        逐章确认、批末对账、重试退避都由 run_creation_batch /
        run_edit_batch / reschedule_on_manage_page 决定**——这里不重新判断，
        也就不会出现「Web 端悄悄允许跳过失败章继续」这种事。
        """
        with self._lock:
            if self._job and self._job.get("running"):
                return {"ok": False, "error": "已有任务在运行"}
            self._cancel.clear()
            job_id = int(time.time() * 1000)
            self._job = {"id": job_id, "running": True, "mode": params.get("mode")}
        fut = self._submit(self._run_impl(job_id, params))
        fut.add_done_callback(lambda f: self._on_job_done(job_id, f))
        return {"ok": True, "jobId": job_id}

    def _on_job_done(self, job_id, fut):
        with self._lock:
            if self._job and self._job.get("id") == job_id:
                self._job["running"] = False
        try:
            exc = fut.exception()
        except Exception:
            exc = None
        # 走到了这里说明协程本身抛了（`_run_impl` 已经兜住普通异常并推了
        # result，所以这里只剩「result 那条路都没走完」的意外）。此时没有
        # result 可弹，必须补一条 error，否则任务会静默消失。
        # 判据是「没有异常才不推」——不能无条件推，否则正常跑完也会多弹一条。
        if exc:
            self.bus.push("error", message=f"任务异常结束: {exc}")

    def cancel_run(self):
        with self._lock:
            running = bool(self._job and self._job.get("running"))
            qrunner = self._qidian_runner
        if not running:
            return {"ok": False, "error": "当前没有运行中的任务"}
        self._cancel.set()
        if qrunner is not None:
            qrunner.request_stop()
            self._log("已请求停止起点任务，将在当前字完成后保存草稿并停下")
        else:
            self._log("已请求停止，将在当前章节结束后停下")
        return {"ok": True}

    def job_status(self):
        with self._lock:
            return dict(self._job) if self._job else {"running": False}

    async def _run_impl(self, job_id, params):
        mode = params.get("mode")
        try:
            if mode == "reschedule":
                result = await self._run_reschedule(params)
            elif mode == "edit":
                result = await self._run_edit(params)
            else:
                result = await self._run_creation(params)
        except Exception as e:
            fu.logger.exception("任务异常")
            # **只推 result，不再同时推一条 error**：两者带的是同一句原因，
            # 前端各弹一次就成了「一个 toast + 一个模态框」，用户得关两次、
            # 还以为出了两件事。result 的弹窗更完整（带「未能开始上传」和
            # 失败清单），留它就够。异常细节在日志里。
            result = {"ok": False, "error": str(e)}
        self.bus.push("result", jobId=job_id, **result)
        return result

    def _match_edit(self, params: dict):
        """修改内容模式的匹配：本地章节 ↔ 平台章节，按章号。

        与 GUI 的 _matched_edit 同一条路：本地解析 → 平台章节 → match_chapters
        → 章号筛选。只是这里平台章节是现拉的（前端传进来），不是缓存。
        """
        parsed, err = self._parse_for_run(params)
        if err or not parsed:
            return []
        platform = params.get("platformChapters") or []
        matched, _unmatched = fu.match_chapters(parsed, platform)
        spec = params.get("reschedFilter") or ""
        if spec:
            matched = fu.filter_by_chapter_spec(
                matched, spec, key=lambda m: m[2])
        return matched

    def _parse_for_run(self, opts: dict):
        """按与 scan_chapters 完全相同的规则重新解析本地章节。

        为什么不把正文经过 JS 桥传过来：一章正文几千字，几百章就是几 MB，
        而且前端手里那份是「预览时的快照」——用户在预览之后改了文件，
        发出去的就会是旧正文。**执行时重新读盘**才是唯一正确的来源。
        """
        directory = opts.get("directory") or ""
        d = Path(str(directory or '')).expanduser()
        if not directory or not d.is_dir():
            return None, "目录不存在或不可读"
        files = fu.get_md_files(d)
        if opts.get("volume_files"):
            # 与 scan_chapters 的卷模式同一条路：每个文件拆成一整卷的多章，
            # 保持 files/parsed 对齐（同一卷的章共享同一个路径）。
            vols, _probs = fu.parse_volume_files(files)
            # 用核心里那份判定：只有一卷时自动取它，多卷没指定才报错。
            # 在这里各写一份「有 target 就筛」会让单卷作品在没有 targetVolume
            # 时把全部卷发出去——而单卷本来就该自动选。
            names = "、".join(v["name"] for v in vols)
            target, why = fu.resolve_batch_volume(
                vols, str(opts.get("targetVolume") or ""))
            if why:
                return None, why + (f"\n  可用：{names}" if names else "")
            # **只发选中的那一卷**。新建章进的是平台当前选中的卷，
            # 混着发别的卷的章会把它们一起塞进那个卷——卷归属发完就改不回来。
            vols = [v for v in vols if v["name"] == target]
            flat_files, flat_parsed = [], []
            for v in vols:
                for item in v["items"]:
                    flat_files.append(Path(v["path"]))
                    flat_parsed.append(item)
            files, parsed = flat_files, flat_parsed
        else:
            files, parsed = fu.parse_md_files(files)

        before, after = opts.get("before"), opts.get("after")
        if before or after:
            files, parsed = _filter_by_mtime(files, parsed, before, after)

        if opts.get("unique_titles"):
            parsed = fu.deduplicate_titles(parsed)

        spec = opts.get("chapters") or ""
        if spec:
            idx = list(range(len(parsed)))
            kept_idx = fu.filter_by_chapter_spec(
                idx, spec, key=lambda i: parsed[i][0])
            parsed = [parsed[i] for i in kept_idx]
            files = [files[i] for i in kept_idx]

        return list(parsed), None

    async def _preflight_volumes(self, book_id: str, params: dict):
        """上传前的卷名核对。返回 None = 可以继续；返回 dict = 必须中止的结论。

        为什么必须在上传路径里做（而不只是那个只读的核对按钮）：
        新章进的是**平台当前选中的卷**，而不是文件里写的那个卷。本地若按
        「第一卷 / 第二卷 / 第三卷」拆成三批依次发，而卷选择没跟着换，三批
        就会落进同一处——2026-12 用户实测：三卷全进了第一卷。

        工具没有建卷能力，唯一负责任的做法是**缺卷就停**，并把平台现有的
        卷名和本地卷名列出来，让用户先去网页端把卷建好。
        """
        try:
            d = Path(params.get("directory") or "")
            files = fu.get_md_files(d)
            volumes, _probs = fu.parse_volume_files(files)
        except Exception as e:
            return {"ok": False, "error": f"读取卷文件失败：{e}"}
        if not volumes:
            return None      # 没解析出卷，交给后面的常规校验去报错

        # 这次只发**一卷**（_parse_for_run 按 targetVolume 过滤），所以只核对
        # 这一卷在不在平台上。要求所有本地卷都建好会把「先发第一卷、后两卷
        # 还没建」这种正常排期误拦下来——而发布本来就是一卷一卷来的。
        # 只有一卷时自动取那一卷；多卷没选则在这里就停（与 _parse_for_run
        # 同一份判定）。两边都判不算重复：_run_creation 先跑 _parse_for_run，
        # 正常情况下这句永远不会命中，它是换人重排调用顺序时的兜底。
        target, why = fu.resolve_batch_volume(
            volumes, str(params.get("targetVolume") or ""))
        if why:
            return {"ok": False, "error": why}
        volumes = [v for v in volumes if v["name"] == target]

        items, _sig, vols = await self._fetch_platform_items(book_id)
        if items is None:
            # 拉不到平台数据时**不能当成「卷都在」放行**——那等于关掉了
            # 唯一的卷名护栏。但也不该让一次网络抖动卡死整个上传：
            # 交给用户决定，默认中止。
            return {"ok": False,
                    "error": "无法读取平台卷列表，为避免章节落到错误的卷，已中止。"
                             "请检查登录状态后重试。"}

        # 平台卷名通常带「第N卷：」前缀（如「第二卷：百道炼长生」），而本地
        # 卷名在解析时已经把这个前缀去掉了（「百道炼长生」）。**两边都要
        # 规范化后再比**——2026-12 用户实测：平台明明有「第二卷：百道炼长生」，
        # 却被报成「缺少此卷」。只规范化本地一边等于永远对不上。
        plat_raw = []
        for v in (vols or []):
            n = v.get("volume_name") or v.get("text") if isinstance(v, dict) else str(v)
            if n:
                plat_raw.append(str(n))

        # 显示用原名，比较用规范化名
        plat_norm = {}
        for raw in plat_raw:
            plat_norm.setdefault(fu.volume_name_from_path(Path(raw)), raw)
        plat_names = plat_raw

        local_names = [v["name"] for v in volumes]
        missing = [n for n in local_names if n not in plat_norm]

        # 平台是单卷书（拿不到卷列表）时不拦：没有「卷」这个概念可对。
        if not plat_names:
            return None

        if missing:
            # 把两边名字都列出来（含规范化后的样子），否则用户看到两个
            # 长得一样的名字被报成不一致，只会以为工具坏了。
            plat_detail = "\n".join(
                f"    · {raw}" + ("" if norm == raw else f"  → 按「{norm}」比对")
                for norm, raw in plat_norm.items())
            return {
                "ok": False,
                "error": (
                    f"平台上缺少这些卷：{'、'.join(missing)}。\n\n"
                    f"平台现有卷（{len(plat_detail.splitlines())} 个）：\n"
                    f"{plat_detail}\n\n"
                    f"本地卷名（已去掉「第N卷」前缀）：{'、'.join(local_names)}\n\n"
                    f"新章只能进平台上已经存在的卷。若就这样发，这些章会全部"
                    f"落进平台当前的默认卷（用户实测过三卷全进第一卷）。\n"
                    f"请先在网页端把上面缺的卷建好，再重新上传。"),
                "missingVolumes": missing,
                "platformVolumes": plat_names,
            }

        # 本地卷比平台多时（顺序对不上也算）也提示：一批一批发时，
        # 「第几批」与「平台上第几卷」必须能对上。
        if len(local_names) > len(plat_names):
            return {
                "ok": False,
                "error": (
                    f"本地有 {len(local_names)} 卷，平台上只有 {len(plat_names)} 卷。"
                    f"继续发会把这些章送进平台当前的默认卷。"
                    f"请先在网页端补齐卷。"),
                "platformVolumes": plat_names,
            }
        return None

    async def _fetch_platform_items(self, book_id: str):
        """取平台章节与卷列表。失败返回 (None, None, None)，不抛。"""
        if not fu.AUTH_FILE.exists():
            return None, None, None
        try:
            async with fu.async_playwright() as p:
                browser, context = await fu.create_context(p, headless=True)
                page = await context.new_page()
                try:
                    url = fu.CHAPTER_MANAGE_URL_TPL.format(book_id=book_id)
                    if not await fu.goto_with_login_retry(page, url):
                        return None, None, None
                    items, sig, vols = await fu.fetch_chapter_items(page, book_id)
                    await fu.save_auth(context)
                    return items, sig, vols
                finally:
                    await fu.close_browser_safely(browser)
        except Exception as e:
            fu.logger.warning(f"读取平台卷列表失败: {e}")
            return None, None, None

    async def _run_creation(self, params):
        mode = params.get("mode")  # schedule | publish | draft
        book_id = params.get("bookId")
        parsed, err = self._parse_for_run(params)
        if err:
            return {"ok": False, "error": err}
        if not parsed:
            return {"ok": False, "error": "没有要上传的章节"}

        # 卷模式：**上传前必须先确认平台上存在同名卷**。
        #
        # 2026-12 用户实测踩到：三卷全都传进了第一卷。原因是平台新建章只能
        # 追加到全书末尾，而代码从未在上传路径上核对过卷名——核对只做在
        # 「核对卷同步」那个只读按钮里，用户不点就直接发了。
        #
        # 建卷是工具做不到的事（仓库里没有任何建卷代码），所以这里只能在
        # 缺卷时**硬性拦住**，并把平台现有的卷名列清楚。宁可让用户先去建卷，
        # 也不能让整卷悄悄落进别的卷——那是发完就改不回来的。
        if params.get("volume_files"):
            bad = await self._preflight_volumes(book_id, params)
            if bad:
                return bad

        schedule = None
        if mode == "schedule":
            schedule = [tuple(x) for x in params.get("schedule") or []]
            if not schedule:
                return {"ok": False, "error": "定时发布需要先算好排期"}

        cfg = fu.load_config()
        new_url = fu.NEW_CHAPTER_URL_TPL.format(book_id=book_id)
        total = len(parsed)
        is_draft_mode = (mode == "draft")

        async with fu.async_playwright() as p:
            browser, context = await fu.create_context(
                p, headless=bool(params.get("headless")))
            page = await context.new_page()
            try:
                await page.goto(new_url)
                try:
                    await fu.wait_for_editor_ready(page)
                except Exception as e:
                    return {"ok": False,
                            "error": f"无法进入编辑器（{e}），请检查 Book ID 和登录状态"}

                # 上传前过滤：平台上（存草稿还要加草稿箱）已有的章不再重发。
                # 判定在核心（filter_already_uploaded），CLI / GUI 是同一份。
                # 取不到平台现状就**中止**——当成「什么都没有」全发一遍，
                # 等于重跑一次多出一整套重复章节，而新建章只能追加到卷尾。
                try:
                    parsed, schedule, skipped, _keep = (
                        await fu.filter_already_uploaded(
                            book_id, parsed, is_draft=is_draft_mode,
                            schedule=schedule))
                except fu.SnapshotUnavailable as e:
                    return {"ok": False,
                            "error": f"无法确认哪些章已经在平台上，"
                                     f"已中止（不重发是硬约束）：{e}"}
                skip_line = ""
                if skipped:
                    skip_line = fu.skipped_existing_message(
                        skipped, is_draft=is_draft_mode)
                    if skip_line:
                        self._log(skip_line)
                    self._log(f"这一批：本地 {total} 章，"
                              f"需上传 {len(parsed)} 章")
                if not parsed:
                    return {"ok": True, "success": 0, "failed": 0,
                            "total": total, "skippedExisting": len(skipped),
                            "skipLine": skip_line or fu.NOTHING_TO_UPLOAD,
                            "summary": fu.NOTHING_TO_UPLOAD,
                            "failList": [], "failHint": ""}
                total = len(parsed)

                def progress_cb(done, tot):
                    self.bus.push("progress", scope="batch",
                                  done=done, total=tot)

                success, failed, fail_list = await fu.run_creation_batch(
                    page, parsed, new_url, book_id=book_id,
                    schedule=schedule, is_draft=is_draft_mode,
                    use_ai=bool(params.get("useAi")),
                    max_retries=cfg.get("max_retries", 2),
                    delay=cfg.get("delay_between_chapters", 3),
                    cancel_check=self._cancel.is_set,
                    progress_cb=progress_cb,
                    err_tag_fn=lambda i: f"web_{i}",
                    # 卷模式：告诉批次「这批章该进哪一卷」。批次会在建章**之前**
                    # 把平台切到这一卷——新建章进的是平台当前选中的卷，不先切
                    # 就会全落进默认的第一卷（2026-12 实测）。
                    target_volume=str(params.get("targetVolume") or ""),
                )
                await fu.save_auth(context)
                # 「一章都没成功、且失败清单第一行是『卷切换失败』」= 根本没开跑。
                # 这种情况必须把真正原因带出去：只报「成功 0 失败 123」用户会
                # 以为工具直接退出了（2026-12 实测，切卷失败时正是如此）。
                setup_failed = (
                    success == 0 and bool(fail_list)
                    and fail_list[0][0] == "卷切换失败")
                # 摘要用核心那份「上传完成」措辞（没失败就不提失败），
                # 前端直接显示它，不再在 TS 里另写一句。
                summary = (fu.upload_done_message(success, failed)
                           if not setup_failed else fu.batch_summary_line(
                               success, failed))
                return {
                    "ok": not setup_failed,
                    "error": fail_list[0][1] if setup_failed else None,
                    "success": success,
                    "failed": failed,
                    "total": total,
                    # 平台已有而跳过的章数：前端据此在完成提示里说清
                    # 「确认框说 N 章、实际发 M 章」的差额是哪来的。
                    "skippedExisting": len(skipped),
                    "skipLine": skip_line,
                    "summary": summary,
                    "failList": _jsonable(fail_list),
                    "failHint": fu.compress_chapter_nums(
                        [int(n) for n, _ in _numbered(fail_list)]) or "",
                }
            finally:
                await fu.close_browser_safely(browser)

    async def _run_edit(self, params):
        matched = self._match_edit(params)
        if not matched:
            return {"ok": False, "error": "没有匹配到要修改的章节"}
        cfg = fu.load_config()
        async with fu.async_playwright() as p:
            browser, context = await fu.create_context(
                p, headless=bool(params.get("headless")))
            page = await context.new_page()
            try:
                def progress_cb(done, tot):
                    self.bus.push("progress", scope="batch",
                                  done=done, total=tot)

                success, failed, skipped, fail_list = await fu.run_edit_batch(
                    page, matched,
                    use_ai=bool(params.get("useAi")),
                    max_retries=cfg.get("max_retries", 2),
                    delay=cfg.get("delay_between_chapters", 3),
                    cancel_check=self._cancel.is_set,
                    progress_cb=progress_cb,
                )
                await fu.save_auth(context)
                return {
                    "ok": True,
                    "success": success,
                    "failed": failed,
                    "skipped": skipped,
                    "summary": fu.batch_summary_line(success, failed, skipped),
                    "failList": _jsonable(fail_list),
                }
            finally:
                await fu.close_browser_safely(browser)

    async def _run_reschedule(self, params):
        book_id = params.get("bookId")
        platform = params.get("platformChapters") or []
        if not platform:
            return {"ok": False, "error": "章节列表尚未加载"}
        # 与 GUI _on_upload_reschedule 同一条路：倒序 → 只留待发布 → 章号筛选
        # → compute_schedule → build_schedule_map。排期未变的章不进 map。
        pending = [ch for ch in reversed(platform)
                   if "待发布" in str(ch.get("status", ""))]
        if not pending:
            return {"ok": False, "error": "这部作品里没有「待发布」状态的章节"}
        spec = params.get("reschedFilter") or ""
        if spec:
            pending = fu.filter_by_chapter_spec(
                pending, spec, key=lambda ch: ch.get("chapterNum"))
        if not pending:
            return {"ok": False, "error": "当前的章节号筛选把待发布章节都排除了"}

        schedule = fu.compute_schedule(
            len(pending), params.get("startDate") or "",
            params.get("times") or "08:00", max(1, int(params.get("perDay") or 1)))
        built, dup_titles, unchanged, order = fu.build_schedule_map(pending, schedule)
        schedule_map = dict(built)
        if not schedule_map:
            return {"ok": False,
                    "error": f"{len(pending)} 个待发布章节的排期与平台现有一致，无需修改"}
        cfg = fu.load_config()
        current_times = {str(k): tuple(v)
                         for k, v in (params.get("currentTimes") or {}).items()}
        async with fu.async_playwright() as p:
            browser, context = await fu.create_context(
                p, headless=bool(params.get("headless")))
            page = await context.new_page()
            try:
                success, failed = await fu.reschedule_on_manage_page(
                    page, book_id, schedule_map,
                    max_retries=cfg.get("max_retries", 2),
                    delay=1,
                    cancel_check=self._cancel.is_set,
                    progress_cb=lambda done, tot: self.bus.push(
                        "progress", scope="batch", done=done, total=tot),
                    volume_text=params.get("volume") or "",
                    volume_texts=params.get("volumeTexts") or None,
                    order=params.get("order", "desc"),
                    current_times=current_times or None,
                )
                await fu.save_auth(context)
                return {
                    "ok": True,
                    "success": success,
                    "failed": failed,
                    "summary": fu.batch_summary_line(success, failed),
                }
            finally:
                await fu.close_browser_safely(browser)

    # ---- 起点「作家助手」薄桥接 -----------------------------------------

    def qidian_save_config(self, patch: dict):
        """规范化并持久化起点配置到 config.json['qidian']。"""
        cfg = fu.load_config()
        merged = dict(cfg.get("qidian") or {})
        merged.update(patch or {})
        norm = qd.normalize_qidian_config(merged)
        cfg["qidian"] = norm
        _atomic_write_json(fu.CONFIG_FILE, cfg)
        return {"ok": True, "config": norm}

    def qidian_probe(self, app_path: str = "", port: int = 9223):
        """探测本机起点桌面客户端及 CDP 可用性。"""
        async def _go():
            return await qd.probe_qidian_desktop(
                app_path=str(app_path or ""),
                port=int(port or 9223),
                timeout_s=5.0,
            )

        res = _jsonable(_call_async(self, _go()))
        self._qidian_probe_cache = res
        return res

    async def _resolve_qidian_probe(self, qcfg: dict):
        if qcfg.get("driver") != "auto":
            return None
        if self._qidian_probe_cache is not None:
            return self._qidian_probe_cache
        rep = await qd.probe_qidian_desktop(
            app_path=qcfg["app_path"], port=qcfg["cdp_port"], timeout_s=4.0
        )
        self._qidian_probe_cache = rep
        return rep

    def _effective_qidian_account(self, account: str = "") -> str:
        acc = (account or "").strip()
        if acc:
            return acc
        st = _read_json_file(fu.GUI_STATE_FILE)
        saved = str(st.get("qidian_account") or "").strip()
        if saved and qd.qidian_auth_path(saved).exists():
            return saved
        return ""

    def qidian_clear_checkpoint(self):
        """清空起点断点台账 .qidian_checkpoint.json。"""
        qd.CheckpointStore().clear()
        return {"ok": True}

    def qidian_start_login(self, account: str = "", driver: str = "auto"):
        """打开起点窗口等待人工登录，用户点「登录完成」后保存会话。"""
        if self._qidian_login_wait is not None:
            return {"ok": False, "error": "起点登录窗口已打开"}
        ev = threading.Event()
        done_ev = threading.Event()
        self._qidian_login_wait = ev
        self._qidian_login_done = done_ev
        self._qidian_login_cancel = False

        async def _login_flow():
            cfg = fu.load_config()
            qcfg = qd.normalize_qidian_config(cfg.get("qidian"))
            qcfg["driver"] = driver or qcfg["driver"]
            qcfg["headless"] = False
            probe_rep = await self._resolve_qidian_probe(qcfg)
            drv = qd.create_qidian_driver(qcfg, account=account or "", probe_report=probe_rep)
            await drv.connect()
            try:
                while not ev.is_set() and not self._qidian_login_cancel:
                    await asyncio.sleep(0.2)
                if not self._qidian_login_cancel and hasattr(drv, "save_auth"):
                    await drv.save_auth()
                    st = _read_json_file(fu.GUI_STATE_FILE)
                    st["qidian_account"] = (account or "").strip()
                    _atomic_write_json(fu.GUI_STATE_FILE, st)
            finally:
                try:
                    await drv.close()
                finally:
                    self._qidian_login_wait = None
                    done_ev.set()

        self._submit(_login_flow())
        return {"ok": True}

    def qidian_finish_login(self):
        if self._qidian_login_wait is None:
            return {"ok": False, "error": "当前没有进行中的起点登录"}
        done_ev = self._qidian_login_done
        self._qidian_login_wait.set()
        if done_ev is not None:
            done_ev.wait(timeout=6.0)
        return {"ok": True}

    def qidian_cancel_login(self):
        self._qidian_login_cancel = True
        if self._qidian_login_wait is not None:
            self._qidian_login_wait.set()
        return {"ok": True}

    def qidian_refresh_books(self, account: str = "", driver: str = "auto"):
        """拉取起点账号作品列表。"""
        eff_account = self._effective_qidian_account(account)

        async def _go():
            cfg = fu.load_config()
            qcfg = qd.normalize_qidian_config(cfg.get("qidian"))
            if driver:
                qcfg["driver"] = driver
            probe_rep = await self._resolve_qidian_probe(qcfg)
            # 拉取作品列表走静默后台，避免每次刷新闪出一个浏览器窗口
            if qcfg["driver"] == "web" or (
                qcfg["driver"] == "auto" and not (probe_rep and probe_rep.get("cdp_ok"))
            ):
                qcfg["headless"] = True
            drv = qd.create_qidian_driver(qcfg, account=eff_account, probe_report=probe_rep)
            await drv.connect()
            try:
                books = await drv.list_books()
                if hasattr(drv, "save_auth"):
                    await drv.save_auth()
                return {
                    "ok": True,
                    "books": [
                        {
                            "bookId": b.book_id,
                            "name": b.name,
                            "status": b.status,
                            "volumes": list(b.volumes),
                        }
                        for b in books
                    ],
                }
            except (qd.QidianAuthRequiredError, qd.QidianCaptchaBlockedError) as e:
                return {"ok": False, "sessionExpired": True, "error": str(e)}
            finally:
                await drv.close()

        try:
            return _jsonable(_call_async(self, _go()))
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def qidian_start_run(self, params: dict):
        """在后台启动起点拟人逐字批量投稿任务。"""
        with self._lock:
            if self._job and self._job.get("running"):
                return {"ok": False, "error": "已有任务在运行"}
            self._cancel.clear()
            job_id = int(time.time() * 1000)
            self._job = {"id": job_id, "running": True, "mode": "qidian_" + str(params.get("mode") or "draft")}
        fut = self._submit(self._run_qidian_impl(job_id, params))
        fut.add_done_callback(lambda f: self._on_job_done(job_id, f))
        return {"ok": True, "jobId": job_id}

    def qidian_pause_run(self):
        with self._lock:
            qr = self._qidian_runner
        if qr is None:
            return {"ok": False, "error": "当前没有运行中的起点任务"}
        qr.pause()
        self._log("已暂停起点逐字输入")
        return {"ok": True}

    def qidian_resume_run(self):
        with self._lock:
            qr = self._qidian_runner
        if qr is None:
            return {"ok": False, "error": "当前没有运行中的起点任务"}
        qr.resume()
        self._log("已恢复起点逐字输入")
        return {"ok": True}

    def qidian_stop_run(self):
        with self._lock:
            qr = self._qidian_runner
        if qr is None:
            return {"ok": False, "error": "当前没有运行中的起点任务"}
        self._cancel.set()
        qr.request_stop()
        self._log("已请求停止并保存草稿")
        return {"ok": True}

    async def _run_qidian_impl(self, job_id: int, params: dict):
        try:
            directory = Path(str(params.get("directory") or "")).expanduser()
            if not params.get("directory") or not directory.is_dir():
                res = {"ok": False, "error": "章节目录不存在或不可读"}
                self.bus.push("result", jobId=job_id, **res)
                return res

            jobs, probs = load_qidian_chapters(
                directory,
                volume_files=bool(params.get("volume_files")),
                volume_name=str(params.get("volume") or ""),
                unique_titles=bool(params.get("unique_titles")),
                chapters_spec=str(params.get("chapters") or ""),
                modified_after=str(params.get("after") or ""),
                modified_before=str(params.get("before") or ""),
            )
            for pr in probs:
                self._log(pr, level="warning")
            if not jobs:
                res = {"ok": False, "error": "没有匹配到可投稿的章节"}
                self.bus.push("result", jobId=job_id, **res)
                return res

            mode = str(params.get("mode") or "draft")
            if mode == "schedule":
                attach_qidian_schedule(
                    jobs,
                    schedule_date=str(params.get("startDate") or ""),
                    times=str(params.get("times") or "08:00"),
                    per_day=int(params.get("perDay") or 1),
                )

            cfg = fu.load_config()
            qcfg = qd.normalize_qidian_config(cfg.get("qidian"))
            if params.get("qidianConfig"):
                qcfg = qd.normalize_qidian_config({**qcfg, **params["qidianConfig"]})

            probe_rep = await self._resolve_qidian_probe(qcfg)
            eff_account = self._effective_qidian_account(str(params.get("account") or ""))

            driver = qd.create_qidian_driver(
                qcfg,
                account=eff_account,
                probe_report=probe_rep,
            )
            typing_cfg = qd.TypingConfig(
                wpm_min=qcfg["wpm_min"],
                wpm_max=qcfg["wpm_max"],
                typo_rate=qcfg["typo_rate"],
                ime_mode=qcfg["ime_mode"],
            )
            runner = qd.QidianRunner(
                driver,
                typing_cfg,
                prevent_sleep=qcfg["prevent_sleep"],
                max_retries=cfg.get("max_retries", 2),
            )
            with self._lock:
                self._qidian_runner = runner

            def on_batch(done, total):
                self.bus.push("progress", scope="batch", done=done, total=total)

            def on_typing(prog):
                self.bus.push(
                    "progress",
                    scope="typing",
                    done=prog.typed_chars,
                    total=prog.total_chars,
                    liveWpm=round(prog.live_wpm, 1),
                    etaSeconds=round(prog.eta_seconds, 1),
                )

            def on_ev(level, msg):
                self._log(msg, level=level)

            try:
                batch_res = await runner.run_batch(
                    book_id=str(params.get("bookId") or ""),
                    volume=str(params.get("volume") or ""),
                    chapters=jobs,
                    mode=mode,
                    resume_policy=str(params.get("resumePolicy") or "ask"),
                    is_cancelled=self._cancel.is_set,
                    on_batch_progress=on_batch,
                    on_typing_progress=on_typing,
                    on_event=on_ev,
                )
            finally:
                with self._lock:
                    self._qidian_runner = None

            result = _jsonable({
                "ok": batch_res.ok,
                "status": batch_res.status,
                "error": None if (batch_res.ok or batch_res.success > 0) else batch_res.summary,
                "success": batch_res.success,
                "failed": batch_res.failed,
                "skipped": batch_res.skipped,
                "total": batch_res.total,
                "summary": batch_res.summary,
                "failList": batch_res.fail_list,
                "failHint": batch_res.fail_hint,
                "reconcileMissing": batch_res.reconcile_missing,
                "conflictDetail": batch_res.conflict_detail,
            })
        except Exception as e:
            fu.logger.exception("起点任务异常")
            result = {"ok": False, "error": str(e)}
        self.bus.push("result", jobId=job_id, **result)
        return result


def _numbered(fail_list):
    """从核心的失败清单里挑出能转成章号的项。

    fail_list 的标签格式由核心决定（``第12章`` 之类），这里不解析它——
    解析中文标签是把措辞当协议，改一句话就静默失效。只认能直接 int 的。
    """
    for label, _reason in fail_list:
        try:
            yield int(label), _reason
        except (TypeError, ValueError):
            continue


def _dup_titles(parsed):
    counts = {}
    for _, title, _ in parsed:
        counts[title] = counts.get(title, 0) + 1
    return [t for t, c in counts.items() if c > 1]


def _parse_dt(raw: str) -> datetime | None:
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt)
        except (ValueError, TypeError):
            continue
    return None


def _call_async(api: Api, coro):
    """同步 JS 调用 → 后台循环里跑完再返回。

    pywebview 的 js_api 方法本身就是同步返回 Promise，所以这里可以用
    ``future.result()`` 阻塞该工作线程；UI 线程不受影响。
    """
    return api._submit(coro).result()
