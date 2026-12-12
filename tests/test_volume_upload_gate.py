# -*- coding: utf-8 -*-
"""卷模式上传前必须核对卷名，缺卷就停。

## 为什么需要这条守卫（真实事故）

2026-12 用户实测：本地三卷（青萍起微末 / 百道炼长生 / 孤城祭山河）依次上传，
**结果三卷的章全部进了平台的第一卷**。

根因不是解析错了（解析出 123 章是对的），而是**上传路径从未核对卷名**：
核对只做在「核对卷同步」那个只读按钮里，用户不点就直接发了。而平台的新建章
只能追加到全书末尾——三批依次发，全堆在同一处。

这条测试钉住：
  1) 平台缺卷 → 必须返回错误，而不是放行；
  2) 平台卷齐了 → 放行；
  3) 单卷书（拿不到卷列表）→ 放行，别把没有「卷」概念的书也拦死；
  4) **读不到平台数据时不放行**——拿不到卷列表就当成「卷都在」等于把护栏
     关掉了，那会重演同一场事故。

运行:  python tests/test_volume_upload_gate.py
"""
import asyncio
import sys
import tempfile
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web" / "bridge"))

import api as bridge  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


d = Path(tempfile.mkdtemp())
(d / "第一卷 青萍起微末.md").write_text("# 第1章 一\n\n正文\n", encoding="utf-8")
(d / "第二卷 百道炼长生.md").write_text("# 第2章 二\n\n正文\n", encoding="utf-8")
(d / "第三卷 孤城祭山河.md").write_text("# 第3章 三\n\n正文\n", encoding="utf-8")

# 多卷时必须指明这一批发哪一卷（只有一卷时才自动取）。首次那批测试用
# targetVolume 显式指定，模拟用户已经在「这一批发哪一卷」里选了卷。
PARAMS = {"volume_files": True, "directory": str(d),
          "targetVolume": "百道炼长生"}


def run_with(vols, items=None, params=None):
    a = bridge.Api()

    async def fake_fetch(book_id):
        return (items if items is not None else []), None, vols

    a._fetch_platform_items = fake_fetch
    return asyncio.run(a._preflight_volumes("b1", params or PARAMS))


print("== 三卷都在平台、且已选一卷 → 放行 ==")
r = run_with([{"volume_name": n} for n in ("青萍起微末", "百道炼长生", "孤城祭山河")])
check("放行", r is None, str(r)[:80])

print("== 多卷但没指定发哪一卷 → 必须拦下（不能平铺成一批） ==")
# 这是 resolve_batch_volume 的核心约束：凭空挑一卷等于把别的卷的章一起
# 建进这一卷，卷归属发完就改不回来（2026-12「三卷全进第一卷」）。
r = run_with([{"volume_name": "青萍起微末"}],
             params={"volume_files": True, "directory": str(d)})
check("拦下", r is not None and r.get("ok") is False, str(r)[:60])
if r:
    check("说清要先选一卷", "选这一批发哪一卷" in r["error"], r["error"][:80])
    check("列出本地可用的卷",
          "百道炼长生" in r["error"] and "孤城祭山河" in r["error"],
          r["error"][:80])

print("== 平台只有第一卷（正是那次事故）→ 必须拦下 ==")
r = run_with([{"volume_name": "青萍起微末"}])
check("拦下", r is not None and r.get("ok") is False, str(r)[:60])
if r:
    check("列出缺少的卷", set(r.get("missingVolumes") or []) == {"百道炼长生"},
          str(r.get("missingVolumes")))
    check("列出平台现有卷", r.get("platformVolumes") == ["青萍起微末"],
          str(r.get("platformVolumes")))
    check("说明会落进别的卷", "落进" in r["error"] or "末尾" in r["error"],
          r["error"][:60])

print("== 平台卷名带「第N卷：」前缀也要认得出来（2026-12 真实截图） ==")
# 平台上的卷名是「第二卷：百道炼长生」，本地解析出来的是「百道炼长生」。
# 只规范化本地一边等于永远对不上——用户会看到「平台明明有这个卷却报缺」。
r = run_with([{"volume_name": "第一卷：青萍起微末"},
              {"volume_name": "第二卷：百道炼长生"}])
check("平台有这一卷（带前缀）→ 放行", r is None, str(r)[:80])
r = run_with([{"volume_name": "第一卷：青萍起微末"}])
check("平台没有这一卷 → 报缺", r is not None
      and r.get("missingVolumes") == ["百道炼长生"],
      str(r.get("missingVolumes") if r else None))

print("== 语义要点：规范化只去前缀与空白，不做模糊匹配 ==")
# 尾随空格会被 strip 掉（合理——那多半是手滑），但**名字不同必须报缺**。
r = run_with([{"volume_name": "青萍起微末"}, {"volume_name": "百道炼长生 "}])
check("尾随空格视为同一个卷（strip 后相等）", r is None, str(r)[:60])
r = run_with([{"volume_name": "青萍起微末"}, {"volume_name": "百道炼长生啊"}])
check("名字真的不同 → 报缺", r is not None
      and "百道炼长生" in (r.get("missingVolumes") or []),
      str(r.get("missingVolumes") if r else None))

print("== 单卷书（平台没有卷列表）→ 放行 ==")
r = run_with([])
check("放行", r is None, str(r)[:80])

print("== 读不到平台数据 → 不能当成「卷都在」 ==")
a = bridge.Api()

async def none_fetch(book_id):
    return None, None, None

a._fetch_platform_items = none_fetch
r = asyncio.run(a._preflight_volumes("b1", PARAMS))
check("拦下", r is not None and r.get("ok") is False, str(r)[:60])
if r:
    check("说明原因", "无法读取平台卷列表" in r["error"], r["error"][:60])

print("== 非卷模式根本不会走进这道门（由 _run_creation 的 if 守着） ==")
src_guard = (ROOT / "web" / "bridge" / "api.py").read_text(encoding="utf-8")
check("门被 `if params.get(\"volume_files\")` 包住",
      'if params.get("volume_files"):\n            bad = await self._preflight_volumes'
      in src_guard)

print("== 卷名两种形态必须能对上（2026-12 工具当场退出） ==")
# 前端传规范化名「百道炼长生」，平台 DOM 里是「第二卷：百道炼长生」。
# SELECT_VOLUME_JS 只认原文精确相等，直接拿规范化名去切必然点不中——
# prepare_target_volume 于是返回失败、整批中止，用户只看到「平台上找不到卷」。
import fanqie_upload as _fu  # noqa: E402

_vols = [{"text": "第一卷：青萍起微末"},
         {"text": "第二卷：百道炼长生"},
         {"text": "第三卷：孤城祭山河"}]

check("规范化名 → 对回平台原文",
      _fu.resolve_volume_display_name(_vols, "百道炼长生") == "第二卷：百道炼长生",
      str(_fu.resolve_volume_display_name(_vols, "百道炼长生")))
check("平台原文 → 原样返回",
      _fu.resolve_volume_display_name(_vols, "第二卷：百道炼长生")
      == "第二卷：百道炼长生")
check("第三卷同样对得上",
      _fu.resolve_volume_display_name(_vols, "孤城祭山河") == "第三卷：孤城祭山河")
check("真的不存在的卷返回 None",
      _fu.resolve_volume_display_name(_vols, "根本没有这卷") is None)
check("空名返回 None", _fu.resolve_volume_display_name(_vols, "") is None)

print("== 建章之前必须先切到目标卷（2026-12 事故的根因） ==")
# 新章进的是**当前选中那一卷**。用户实测：平台建了两卷，上传第二卷的章，
# 结果全进了第一卷（默认卷）——选择器留着上一次的选择，或者干脆没切。
# 所以必须在建章之前把平台切过去；切不过去就中止，别建到错误的地方。
_src = (ROOT / "fanqie_upload.py").read_text(encoding="utf-8")
check("有 prepare_target_volume",
      "async def prepare_target_volume(" in _src)
check("批次在建章前调用它",
      _src.find("prepare_target_volume(page, book_id, target_volume)")
      < _src.find("for i in range(total):"),
      "切卷必须在主循环（建章）之前")
check("切卷失败会中止而不是继续",
      "无法切到目标卷" in _src)
check("新建页用「分卷弹窗」切（不是下拉框）",
      "_VOLUME_DIALOG_QUERY_JS" in _src and "open_volume_dialog" in _src)
check("切换后回读左上角的卷名确认",
      "editor_current_volume" in _src and "切换后页面显示" in _src,
      "读不到当前卷时必须报错，不能当作切好了")
check("读不到卷名时不当作成功",
      "读不到当前卷名" in _src)
check("每章重进新建页都会重切（否则整卷落默认卷）",
      "_enter_new_chapter_page" in _src and
      "_ensure_volume_on_current_page" in _src)
check("弹窗里能找到「新建分卷」入口的线索",
      "新建分卷" in _src)
check("弹窗内点击也用真实鼠标（合成事件不生效）",
      "await page.mouse.click(target[" in _src
      and "await page.mouse.click(okBtn[" in _src)

print("== 只发一卷时，只核对这一卷（别把还没建的后续卷也拦下来） ==")
# 用户的实际节奏是一卷一卷发：第一卷发了，第二、三卷还没在平台建。
# 若按「本地所有卷都必须存在」去拦，这属于正常排期，却会被误判成缺卷。
a2 = bridge.Api()

async def only_first(book_id):
    return [], None, [{"volume_name": "第一卷：青萍起微末"}]

a2._fetch_platform_items = only_first
r = asyncio.run(a2._preflight_volumes(
    "b1", {"volume_files": True, "directory": str(d),
           "targetVolume": "青萍起微末"}))
check("只发第一卷、平台只有第一卷 → 放行", r is None, str(r)[:80])
r = asyncio.run(a2._preflight_volumes(
    "b1", {"volume_files": True, "directory": str(d),
           "targetVolume": "百道炼长生"}))
check("目标卷平台没有 → 只报这一卷", r is not None
      and r.get("missingVolumes") == ["百道炼长生"],
      str(r.get("missingVolumes") if r else None))
r = asyncio.run(a2._preflight_volumes(
    "b1", {"volume_files": True, "directory": str(d),
           "targetVolume": "根本没有"}))
check("目标卷本地也没有 → 先报本地缺（不必开浏览器）",
      r is not None and "没有叫" in r["error"], str(r)[:60])

print("== 三个入口共用同一份「这一批发哪一卷」判定 ==")
# 各写一份的下场是：同一个本地目录、同一个平台状态，三个入口发出去的
# 是不同的章（或一个能跑、一个报错）。
_gsrc = (ROOT / "fanqie_gui.py").read_text(encoding="utf-8")
_bsrc = (ROOT / "web" / "bridge" / "api.py").read_text(encoding="utf-8")
_csrc = (ROOT / "fanqie_upload.py").read_text(encoding="utf-8")
check("核心有 resolve_batch_volume",
      "def resolve_batch_volume(" in _csrc)
check("CLI 用它", "resolve_batch_volume(\n            volumes, getattr(args, \"volume\", None))"
      in _csrc)
check("GUI 用它", "resolve_batch_volume(\n                local_vols, self._get_selected_volume())"
      in _gsrc)
check("Web 用它", "fu.resolve_batch_volume(" in _bsrc)
check("单卷自动选中不要求指定",
      "if len(names) == 1:" in _csrc)
check("GUI 卷模式下拉用本地卷名（平台只有一卷时不显示）",
      "self._show_local_volumes(" in _gsrc)
check("GUI 没选但只有一卷时能继续",
      "resolve_batch_volume(" in _gsrc and "未选择分卷" in _gsrc)

print("== 执行时只解析选中的那一卷 ==")
a3 = bridge.Api()
r3, err3 = a3._parse_for_run({"directory": str(d), "volume_files": True,
                              "targetVolume": "百道炼长生"})
check("只拿到该卷的章", r3 is not None and len(r3) == 1, str(len(r3 or [])))
r4, err4 = a3._parse_for_run({"directory": str(d), "volume_files": True,
                              "targetVolume": "不存在的卷"})
check("卷名不存在时明确报错", r4 is None and "没有叫" in (err4 or ""),
      str(err4)[:60])
r5, err5 = a3._parse_for_run({"directory": str(d), "volume_files": True})
check("多卷不指定 → 报错而不是把三卷平铺",
      r5 is None and "选这一批发哪一卷" in (err5 or ""), str(err5)[:80])

print("== 单卷作品：不指定也要能发（按卷发布不该把单卷堵死） ==")
# 平台上只有一卷时 GUI 的分卷下拉根本不显示，若仍强制选卷，单卷作品就
# 完全用不了按卷发布——而它本来就不存在「混卷」风险。
d1 = Path(tempfile.mkdtemp())
(d1 / "第一卷 青萍起微末.md").write_text(
    "# 第1章 一\n\n正文\n# 第2章 二\n\n正文\n", encoding="utf-8")
a4 = bridge.Api()
r6, err6 = a4._parse_for_run({"directory": str(d1), "volume_files": True})
check("单卷不指定 → 直接用那一卷", r6 is not None and len(r6) == 2,
      str(err6)[:60])

async def single_vol(book_id):
    return [], None, [{"volume_name": "第一卷：青萍起微末"}]

a4._fetch_platform_items = single_vol
r7 = asyncio.run(a4._preflight_volumes(
    "b1", {"volume_files": True, "directory": str(d1)}))
check("单卷不指定 → 前置核对也放行", r7 is None, str(r7)[:80])

print("== 源码级：上传路径必须调用这道门 ==")
src = (ROOT / "web" / "bridge" / "api.py").read_text(encoding="utf-8")
check("_run_creation 里调用了 _preflight_volumes",
      "await self._preflight_volumes(book_id, params)" in src)
check("门在 run_creation_batch 之前",
      src.find("_preflight_volumes(book_id, params)")
      < src.find("await fu.run_creation_batch("),
      "门必须挡在真正写平台之前")

print("== 卷名写法不同也要认得是同一卷（2026-12 用户实测报错） ==")
# 截图里的报错：目标卷「青河夜雨」，弹窗行是「第一卷 青河夜雨」，
# 页面头部回读成「第一卷： 青河夜雨」——一个冒号 + 空格之差，
# 旧代码拿整串比，判成「点了确定之后仍关不掉」，而卷其实已经切好。
_gate_src = (ROOT / "fanqie_upload.py").read_text(encoding="utf-8")
check("有 volume_parts / volume_names_match",
      "def volume_parts(" in _gate_src and "def volume_names_match(" in _gate_src)
check("切卷后回读用宽松判等（不再整串 in / ==）",
      "if not volume_names_match(display, now):" in _gate_src, "回读判据没换")
check("弹窗找行用宽松判等",
      'or volume_names_match(display, r["text"]))' in _gate_src)
check("已在目标卷的短路也用宽松判等",
      "if cur and display_name and volume_names_match(display_name, cur):" in _gate_src)
check("resolve_volume_display_name 兜底用宽松判等",
      "if volume_names_match(want, t):" in _gate_src)

_same = [
    ("第一卷 青河夜雨", "第一卷： 青河夜雨"),
    ("青河夜雨", "第一卷： 青河夜雨"),
    ("青河夜雨", "第一卷 青河夜雨"),
    ("第二卷：百道炼长生", "第2卷 百道炼长生"),
    ("《书》 第一卷： 青河夜雨", "青河夜雨"),
    ("第一卷： 青河夜雨（第1—60章）", "青河夜雨"),
]
for a, b in _same:
    check(f"「{a}」==「{b}」", _fu.volume_names_match(a, b), "被当成不同卷")

_diff = [
    ("第一卷 青河夜雨", "第二卷 青河夜雨"),      # 序数不同，名字相同
    ("第一卷 青河夜雨", "第一卷 青河夜雨二"),    # 名字真的不同
    ("第一卷 青河夜雨", ""),                     # 读不到
    ("", ""),
    ("第一卷，青河夜雨", "第一卷。青河夜雨"),    # 标点不能被压掉
]
for a, b in _diff:
    check(f"「{a}」!=「{b}」", not _fu.volume_names_match(a, b), "被误判成同一卷")

check("resolve_volume_display_name 认识「无前缀 vs 带前缀」",
      _fu.resolve_volume_display_name(
          [{"text": "第一卷： 青河夜雨"}], "青河夜雨") == "第一卷： 青河夜雨")
check("解析结果仍是平台原文（点 DOM 要用原文）",
      "：" in (_fu.resolve_volume_display_name(
          [{"text": "第一卷： 青河夜雨"}], "青河夜雨") or ""))

print("== 分卷弹窗的「开着」判定要看可见性（Arco 关闭后仍挂在 DOM 里） ==")
# Arco Modal 默认 unmountOnExit=false：点完确定，弹窗节点还在，只是
# 外层 display:none。旧检测只看 textContent，于是永远报告"还开着"。
check("查询弹窗时检查可见性", "getClientRects().length === 0" in _gate_src)
check("状态探测也检查可见性",
      "el.getClientRects().length > 0" in _gate_src)
check("两处都排除了 display:none",
      _gate_src.count("display !== 'none'") >= 2)

print("== 分卷弹窗的查询要把「目标卷名」传进去（行可能不带第N卷前缀） ==")
# 2026-12 用户实测：有的分卷行只写「青河夜雨」，不带序数前缀；
# 只按「第N卷」找会把整张列表读成空，进而报「分卷弹窗打不开」。
check("查询 JS 接收 wantName", "(wantName) => {" in _gate_src)
check("行识别留了「不带前缀的卷名」这条路", "const looksLikeVolume = (t) =>" in _gate_src)
check("调用点都传了参数（不再有无参调用）",
      "page.evaluate(_VOLUME_DIALOG_QUERY_JS)" not in _gate_src)
check("切卷路径传的是目标卷名",
      "page.evaluate(_VOLUME_DIALOG_QUERY_JS, display_name)" in _gate_src)
check("一次性切卷路径传的是 want",
      "page.evaluate(_VOLUME_DIALOG_QUERY_JS, want)" in _gate_src)

print()
if FAIL:
    print(f"FAILED {FAIL}")
    sys.exit(1)
print(f"全部通过（{PASS} 断言）")
