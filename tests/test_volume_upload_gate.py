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

PARAMS = {"volume_files": True, "directory": str(d)}


def run_with(vols, items=None):
    a = bridge.Api()

    async def fake_fetch(book_id):
        return (items if items is not None else []), None, vols

    a._fetch_platform_items = fake_fetch
    return asyncio.run(a._preflight_volumes("b1", PARAMS))


print("== 三卷都在平台 → 放行 ==")
r = run_with([{"volume_name": n} for n in ("青萍起微末", "百道炼长生", "孤城祭山河")])
check("放行", r is None, str(r)[:80])

print("== 平台只有第一卷（正是那次事故）→ 必须拦下 ==")
r = run_with([{"volume_name": "青萍起微末"}])
check("拦下", r is not None and r.get("ok") is False, str(r)[:60])
if r:
    check("列出缺少的卷", set(r.get("missingVolumes") or [])
          == {"百道炼长生", "孤城祭山河"}, str(r.get("missingVolumes")))
    check("列出平台现有卷", r.get("platformVolumes") == ["青萍起微末"],
          str(r.get("platformVolumes")))
    check("说明会落进别的卷", "落进" in r["error"] or "末尾" in r["error"],
          r["error"][:60])

print("== 平台卷名带「第N卷：」前缀也要认得出来（2026-12 真实截图） ==")
# 平台上的卷名是「第二卷：百道炼长生」，本地解析出来的是「百道炼长生」。
# 只规范化本地一边等于永远对不上——用户会看到「平台明明有这个卷却报缺」。
r = run_with([{"volume_name": "第一卷：青萍起微末"},
              {"volume_name": "第二卷：百道炼长生"}])
check("只报真正缺的那一卷", r is not None
      and r.get("missingVolumes") == ["孤城祭山河"],
      str(r.get("missingVolumes") if r else None))
r = run_with([{"volume_name": "第一卷：青萍起微末"},
              {"volume_name": "第二卷：百道炼长生"},
              {"volume_name": "第三卷：孤城祭山河"}])
check("三卷带前缀也齐全 → 放行", r is None, str(r)[:80])

print("== 语义要点：规范化只去前缀与空白，不做模糊匹配 ==")
# 尾随空格会被 strip 掉（合理——那多半是手滑），但**名字不同必须报缺**。
r = run_with([{"volume_name": "青萍起微末"}, {"volume_name": "百道炼长生"},
              {"volume_name": "孤城祭山河 "}])
check("尾随空格视为同一个卷（strip 后相等）", r is None, str(r)[:60])
r = run_with([{"volume_name": "青萍起微末"}, {"volume_name": "百道炼长生"},
              {"volume_name": "孤城祭山"}])
check("名字真的不同 → 报缺", r is not None
      and "孤城祭山河" in (r.get("missingVolumes") or []),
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
# 平台新建章节页**没有卷选择器**，新章进的是「章节管理页当前选中的卷」。
# 用户实测：平台建了两卷，上传第二卷的章，结果全进了第一卷（默认卷）。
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

print("== 执行时只解析选中的那一卷 ==")
a3 = bridge.Api()
r3, err3 = a3._parse_for_run({"directory": str(d), "volume_files": True,
                              "targetVolume": "百道炼长生"})
check("只拿到该卷的章", r3 is not None and len(r3) == 1, str(len(r3 or [])))
r4, err4 = a3._parse_for_run({"directory": str(d), "volume_files": True,
                              "targetVolume": "不存在的卷"})
check("卷名不存在时明确报错", r4 is None and "没有叫" in (err4 or ""),
      str(err4)[:60])
r5, _ = a3._parse_for_run({"directory": str(d), "volume_files": True})
check("不指定卷时拿全部（兼容单卷用法）", r5 is not None and len(r5) == 3,
      str(len(r5 or [])))

print("== 源码级：上传路径必须调用这道门 ==")
src = (ROOT / "web" / "bridge" / "api.py").read_text(encoding="utf-8")
check("_run_creation 里调用了 _preflight_volumes",
      "await self._preflight_volumes(book_id, params)" in src)
check("门在 run_creation_batch 之前",
      src.find("_preflight_volumes(book_id, params)")
      < src.find("await fu.run_creation_batch("),
      "门必须挡在真正写平台之前")

print()
if FAIL:
    print(f"FAILED {FAIL}")
    sys.exit(1)
print(f"全部通过（{PASS} 断言）")
