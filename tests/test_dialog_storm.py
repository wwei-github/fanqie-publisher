# -*- coding: utf-8 -*-
"""「上传完一堆弹窗等着点」——弹窗风暴的守卫。

## 用户报的现象

跑完一批上传后，界面一个接一个弹窗，得一个个点掉。查下来是三处叠加：

1. **Web 的结果弹窗按 events 全量重跑**。App.tsx 里那个 effect 依赖 `events`，
   而 events 只追加、从不清空；它只取「最后一条 result」，不记「处理过哪条」。
   于是第二个批次一开始推的第一条日志，就把**第一个批次的完成框**又弹一遍。
   54 章的批 = 弹 55 次，每个 Modal 各带一层遮罩（Arco 每次调用都新建容器）。
2. 同一条 result 末尾无条件 `setRunning(false)`，把「运行中」状态也一起重置，
   第二个批次跑到一半界面就以为结束了。
3. 后端异常时同时推 `error` 和带同一句原因的 `result`，前端 toast + 模态各弹一次。

## 守的是什么

- 结果/通知必须**按事件序号去重**，不是按「最后一条」；
- 事件流本身不负责弹窗（轮询里只允许 progress）；
- 一次失败只弹一个窗；
- 完成文案只有一份（核心），且失败 0 时不提失败。

运行: python tests/test_dialog_storm.py
"""
import re
import subprocess
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fanqie_upload as fu  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


APP = (ROOT / "web" / "src" / "App.tsx").read_text(encoding="utf-8")
BRIDGE = (ROOT / "web" / "bridge" / "api.py").read_text(encoding="utf-8")
GUI = (ROOT / "fanqie_gui.py").read_text(encoding="utf-8")
CORE = (ROOT / "fanqie_upload.py").read_text(encoding="utf-8")


def _fn_body(src, header, end_marker="\n  const ", start_hint=None):
    """取一段源码（粗略）：从 header 到 end_marker 下一次出现。"""
    i = src.find(header) if start_hint is None else src.find(start_hint)
    if i < 0:
        return ""
    j = src.find(end_marker, i + len(header))
    return src[i: j if j > 0 else len(src)]


print("== 轮询里不再直接弹窗（事件是历史，不是「刚刚发生」） ==")
# 取事件轮询那个 effect：从「---- 事件轮询 ----」到下一个 useEffect
poll = ""
_i = APP.find("---- 事件轮询 ----")
if _i >= 0:
    _j = APP.find("useEffect", _i)
    _k = APP.find("}, []);", _j)
    poll = APP[_j: _k if _k > 0 else len(APP)]
check("找到了轮询 effect", bool(poll))
check("轮询里没有 Modal.warning（alert 交给去重 effect）",
      "Modal.warning" not in poll)
check("轮询里没有 Message.error（error 交给去重 effect）",
      "Message.error" not in poll)
check("轮询里仍推进进度条", "setProgress" in poll)

print("== 结果弹窗按序号去重 ==")
# 去重的三个要素：游标 ref、按 seq 过滤、只在有新条目时才处理
check("有 lastResultSeqRef 游标", "lastResultSeqRef" in APP)
check("按 e.seq 过滤", re.search(r"e\.seq\s*>\s*lastResultSeqRef\.current", APP)
      is not None)
check("处理完推进游标",
      "lastResultSeqRef.current = Math.max(lastResultSeqRef.current, e.seq)" in APP)
# 关键：不能再出现「取最后一条 result 就直接弹」的旧写法
check("不再用 [...events].reverse().find(...result)",
      "[...events].reverse().find" not in APP)
check("result 只有一条处理入口", APP.count("kind === 'result'") >= 1)

print("== 通知（alert/error）同样去重，且不与 result 叠成两窗 ==")
check("有 lastNoticeSeqRef 游标", "lastNoticeSeqRef" in APP)
check("按序号过滤 alert/error",
      re.search(r"e\.seq\s*>\s*lastNoticeSeqRef\.current", APP) is not None)


def _between(src, start, end):
    i = src.find(start)
    if i < 0:
        return ""
    j = src.find(end, i + len(start))
    return src[i: j if j > 0 else len(src)]


run_impl = _between(BRIDGE, "async def _run_impl", "def _match_edit")
check("_run_impl 里不再推 error 事件（只推 result）",
      'self.bus.push("error"' not in run_impl, run_impl[-300:])
check("_run_impl 仍然推 result", 'self.bus.push("result"' in run_impl)

print("== setRunning(false) 只在「确实是本批结束」时执行 ==")
# 旧写法把它放在 effect 末尾，等于每条事件都重置一次运行状态。
# 现在同一段代码只在 pending 非空（即真有一条新 result）时才走到末尾。
check("去重 effect 里保留了 setRunning(false)", "setRunning(false)" in APP)
_i = APP.find("lastResultSeqRef.current")
_seg = APP[_i: APP.find("}, [events]);", _i)]
check("setRunning(false) 在去重之后（pending 为空时提前 return）",
      "if (!pending.length) return;" in _seg)

print("== 完成文案只有一份，且失败 0 时不提失败 ==")
check("核心有 upload_done_message", "def upload_done_message(" in CORE)
check("全成功时不提「失败」",
      "失败" not in fu.upload_done_message(54, 0))
check("成功句带章数", "54" in fu.upload_done_message(54, 0))
check("有失败时报数", fu.upload_done_message(52, 2).count("2") >= 1)
check("取消时说的是「未处理」而不是「失败」",
      "未处理" in fu.upload_done_message(10, 3, cancelled=True))
check("取消时不叫「上传完成」",
      "已停止" in fu.upload_done_message(10, 3, cancelled=True))

check("CLI 用共用文案", "upload_done_message(success, failed)" in CORE)
check("GUI 用共用文案", "upload_done_message(success, failed" in GUI)
check("GUI 导入共用文案", "upload_done_message" in GUI)
check("Web 摘要来自核心",
      "fu.upload_done_message(success, failed)" in BRIDGE)
check("TS 不再自己拼第三份完成摘要",
      "完成：成功 ${res.success}" not in APP)

print("== 「按章节号筛选」那句提示只写一份 ==")
check("核心里有 FAIL_HINT_PREFIX", 'FAIL_HINT_PREFIX = "可在「按章节号筛选」里粘贴："' in CORE)
check("vocab 暴露了它", '"failHintPrefix": fu.FAIL_HINT_PREFIX' in BRIDGE)
check("TS 里没有第二份硬编码", "可在「按章节号筛选」里粘贴" not in APP)
check("TS 用 vocab 拼", "{vocab.failHintPrefix}" in APP)

print("== 分卷弹窗失败时必须收掉（否则遮住下一章） ==")
check("有兜底关闭函数", "async def close_volume_dialog(" in CORE)
check("点行/确定/回读只有一份实现",
      "async def _click_volume_row_and_confirm(" in CORE)
# 两个切卷入口都必须走那同一份，不能再各抄一段点击链路
check("switch_volume_on_editor 走共用点击",
      "_click_volume_row_and_confirm(" in _between(
          CORE, "async def switch_volume_on_editor(", "async def volume_options"))
check("switch_volume_on_editor_to 走共用点击",
      "_click_volume_row_and_confirm(" in _between(
          CORE, "async def switch_volume_on_editor_to(", "async def _click_volume"))
# 失败分支都要关弹窗：数一下 close_volume_dialog 的调用次数
check("失败分支多次调用 close_volume_dialog",
      CORE.count("await close_volume_dialog(page)") >= 5,
      str(CORE.count("await close_volume_dialog(page)")))

print("== 批前切卷不再「开两次弹窗 + 切好又 goto 重置」 ==")
prep = _between(CORE, "async def prepare_target_volume(", "\nasync def _return_to_editor")
check("prepare_target_volume 只开一次弹窗",
      "switch_volume_on_editor_to(" in prep
      and "volume_options_on_editor(" not in prep)
batch = _between(CORE, "async def run_creation_batch(", "\n    for i in range(total):")
check("back 步骤不是无条件 goto",
      "for step in (\"enter\", \"switch\", \"back\")" in batch)
check("切卷成功后不再无条件 _to_editor",
      re.search(r"if target_display:\s*\n\s*ok0, why0 = True, \"\"", batch)
      is not None, batch[-600:])

print("== 三个入口都要把 target_volume 传下去 ==")
check("CLI 传了",
      "target_volume=(getattr(args, \"volume\", None) or \"\").strip()" in CORE)
check("GUI 传了", "target_volume=target_volume" in GUI)
check("Web 传了", 'target_volume=str(params.get("targetVolume") or "")' in BRIDGE)
check("CLI 有 --volume 参数", 'up.add_argument(\n        "--volume", metavar="NAME"' in CORE)
# 「这一批发哪一卷」只由核心的 resolve_batch_volume 判定：多卷没选就停，
# 单卷自动取。三个入口各自写一份的下场是同一个目录在不同入口发出不同的章。
check("判定只有一份（resolve_batch_volume）",
      "def resolve_batch_volume(" in CORE)
check("CLI 用它判", "resolve_batch_volume(\n            volumes, getattr(args, \"volume\", None))"
      in CORE)
check("GUI 用它判", "resolve_batch_volume(\n                local_vols, self._get_selected_volume())"
      in GUI)
check("Web 用它判", "fu.resolve_batch_volume(" in BRIDGE)
check("多卷没选就说清要先选一卷",
      "VOLUME_PICK_REQUIRED = \"按卷发布要先选这一批发哪一卷。\"" in CORE)
check("单卷不要求指定", "if len(names) == 1:" in CORE)
check("GUI 卷模式会显示卷选择器",
      'if mode in ("edit", "reschedule", "volume") and has_vols:' in GUI)
# 单卷时平台的下拉根本不显示：卷模式那份必须由**本地卷**填充，否则单卷作品
# 的按卷发布整个没有入口。
check("GUI 卷模式下拉用本地卷名", "self._show_local_volumes(" in GUI)

print("== 卷模式执行时只发选中的那一卷（三个入口同一批章） ==")
# 预览里把所有卷的章平铺在一起（N 卷 M 章）。执行时若不按卷筛，别的卷的章
# 会被一起建进选中的卷——卷归属改不回来，和 2026-12 那次三卷全进第一卷同款。
_up = _between(GUI, "        target_volume = \"\"\n        if mode == \"volume\":",
               "# 确认")
check("GUI 选了卷之后按卷筛章", "keep = [i for i, f in enumerate(files)" in _up,
      _up[-300:])
check("GUI 用核心同一个卷名解析器",
      "volume_name_from_path(Path(f)) == target_volume" in _up)
check("GUI 从核心导入 volume_name_from_path",
      "volume_name_from_path," in GUI.split("from fanqie_upload import")[1][:900])
check("筛完为空时拦下而不是发空批",
      "这一卷在本地没有章" in _up)
check("CLI 也按卷筛",
      "volumes = [v for v in volumes if v[\"name\"] == want]" in CORE)
check("Web 也按卷筛",
      'vols = [v for v in vols if v["name"] == target]' in BRIDGE)

print("== 失败弹窗标题不再一律写「未能开始上传」 ==")
check("有 jobLabelRef", "jobLabelRef" in APP)
check("上传时设标签", "jobLabelRef.current = mode === 'edit' ? '修改' : '上传'" in APP)
check("重排/修复排期/清草稿各自设标签",
      "jobLabelRef.current = '章节重排'" in APP
      and "jobLabelRef.current = '修复排期'" in APP
      and "jobLabelRef.current = '清空草稿箱'" in APP)
check("标题用变量拼", "未能开始${jobLabelRef.current}" in APP)
check("不再写死「未能开始上传」", "title: '未能开始上传'" not in APP)

print("== 按卷更新 run=True 也要推 result（否则界面停在运行中） ==")
volup = _between(BRIDGE, "async def _volume_update_impl", "def volume_sync")
check("run=True 时推 result", 'if run:\n            self.bus.push("result"' in volup,
      volup[-400:])
check("预览不推 result（预览不是任务结束）",
      "if run:" in volup)


def _opts(*cmd):
    out = subprocess.run([sys.executable] + list(cmd) + ["-h"],
                         capture_output=True, text=True,
                         encoding="utf-8", errors="replace",
                         cwd=str(ROOT)).stdout or ""
    return out


print("== CLI 冒烟：新参数真能被 argparse 接住 ==")
up_help = _opts(str(ROOT / "fanqie_upload.py"), "upload")
check("upload -h 列出 --volume", "--volume " in up_help or "--volume\n" in up_help,
      up_help[-300:])
r = subprocess.run(
    [sys.executable, str(ROOT / "fanqie_upload.py"), "upload", "/nonexistent",
     "--volume-files", "--volume", "任意"], capture_output=True,
    text=True, encoding="utf-8", errors="replace", cwd=str(ROOT))
check("卷模式参数能被解析（不是 argparse 报错）",
      "unrecognized arguments" not in (r.stdout + r.stderr),
      (r.stdout + r.stderr)[-200:])

print()
if FAIL:
    print(f"FAILED {FAIL}")
    sys.exit(1)
print(f"全部通过（{PASS} 断言）")
