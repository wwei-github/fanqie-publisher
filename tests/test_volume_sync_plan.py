# -*- coding: utf-8 -*-
"""卷同步计划：三层判据，用本地台账跳过多余的平台核对。

## 守的是什么

章节列表接口**没有正文字段**（`_FETCH_ITEMS_JS` 只拷 title/display_status/
timer_time/create_time/item_id/cant_modify_reason），所以「线上正文和本地
一样吗」无法从接口得知。想逐字比只能一页一页打开编辑页——几百章就是几十分钟。

台账把上次同步时每章的内容指纹记下来，于是：

  第 0 层  文件 mtime+size 没变 → **整卷跳过，连文件都不读**
  第 0 层  文件变了 → 逐章比 hash，相同就跳过
  第 1 层  只有 hash 真变了才去看标题
  第 2 层  标题也相同 → 默认不动（标「待确认」），要逐字比得显式开启

这条测试钉住三件事：
1) **文件没变时，整卷被标 skipped，且不产生任何「待改写」** —— 这正是
   「减少多余核对」的核心承诺，退化了就等于每次都整本重扫。
2) hash 相同的一章不会因为文件被 touch 过就被当成改动。
3) 平台有、本地没有的章只进 online_only，**不进任何待办分类**（工具没有
   删除章节的能力，不能让它看起来像是准备删）。

运行:  python tests/test_volume_sync_plan.py
"""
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


def vfile(d: Path, name: str, body: str) -> Path:
    p = d / name
    p.write_text(body, encoding="utf-8")
    return p


def plat(title, volume_name=None):
    it = {"title": title}
    if volume_name:
        it["volume_name"] = volume_name
    return it


tmp = Path(tempfile.mkdtemp())
p = vfile(tmp, "第一卷 凡人歌.md", """# 第1章 开端

正文一。

# 第2章 转折

正文二。
""")
vols, _ = fu.parse_volume_files([p])
check("解析出 1 卷 2 章", len(vols) == 1 and len(vols[0]["items"]) == 2)

BOOK = "b1"

print("== 首次同步（空台账）：两章都算新增 ==")
plan = fu.volume_sync_plan(vols, [], {}, BOOK)
check("2 章新增", plan["totals"]["new"] == 2, str(plan["totals"]))
check("不改写", plan["totals"]["changed"] == 0, str(plan["totals"]))
check("卷未标 skipped", plan["volumes"][0]["skipped"] is False)

print("== 记账之后再算：整卷跳过（第 0 层命中，零平台开销） ==")
ledger = {}
fu.update_sync_ledger(ledger, BOOK, vols)
plan2 = fu.volume_sync_plan(vols, [], ledger, BOOK)
check("整卷标 skipped", plan2["volumes"][0]["skipped"] is True)
check("没有新增", plan2["totals"]["new"] == 0, str(plan2["totals"]))
check("没有待改写", plan2["totals"]["changed"] == 0, str(plan2["totals"]))
check("两章算「未变」", plan2["totals"]["same"] == 2, str(plan2["totals"]))

print("== 只 touch 文件（内容不变）：仍应全部未变 ==")
import os
os.utime(p, (p.stat().st_atime, p.stat().st_mtime + 100))
vols_t, _ = fu.parse_volume_files([p])
plan3 = fu.volume_sync_plan(vols_t, [], ledger, BOOK)
check("文件 stamp 变了 → skipped=False", plan3["volumes"][0]["skipped"] is False)
check("但两章 hash 相同 → 无新增", plan3["totals"]["new"] == 0, str(plan3["totals"]))
check("也没有待改写", plan3["totals"]["changed"] == 0, str(plan3["totals"]))
check("仍是两章未变", plan3["totals"]["same"] == 2, str(plan3["totals"]))

print("== 平台已有这两章（标题相同）：默认不算待改写 ==")
pf = [plat("第1章 开端"), plat("第2章 转折")]
plan4 = fu.volume_sync_plan(vols_t, pf, {}, BOOK)
check("无新增", plan4["totals"]["new"] == 0, str(plan4["totals"]))
check("标题相同 → 待改写为 0", plan4["totals"]["changed"] == 0, str(plan4["totals"]))
check("也算未变", plan4["totals"]["same"] == 2, str(plan4["totals"]))

print("== 标题不同 → 待改写 ==")
pf2 = [plat("第1章 开端"), plat("第2章 完全不同的标题")]
plan5 = fu.volume_sync_plan(vols_t, pf2, {}, BOOK)   # 空台账：强制走标题比对
check("1 章待改写", plan5["totals"]["changed"] == 1, str(plan5["totals"]))

print("== verify_content=True 时，标题相同的章进 unknown（待确认） ==")
plan6 = fu.volume_sync_plan(vols_t, pf, {}, BOOK, verify_content=True)
check("两章标题都相同 → 两句都进待确认", plan6["totals"]["unknown"] == 2,
      str(plan6["totals"]))

print("== 平台有、本地没有 → 只报告，不进任何待办 ==")
pf3 = pf + [plat("第99章 线上独有")]
plan7 = fu.volume_sync_plan(vols_t, pf3, {}, BOOK)
check("online_only 记 1 章", plan7["totals"]["online_only"] == 1, str(plan7["totals"]))
check("不进待改写", plan7["totals"]["changed"] == 0)
check("不进新增", plan7["totals"]["new"] == 0)
check("条目带章号与标题",
      plan7["online_only"] and plan7["online_only"][0]["num"] == 99,
      str(plan7["online_only"]))
check("明确的卷范围", plan7["volumes"][0]["range"] == (1, 2),
      str(plan7["volumes"][0]["range"]))

print("== 按卷名过滤：别的卷的同号章不能被当成自己的 ==")
vols2, _ = fu.parse_volume_files([vfile(tmp, "第二卷 逆流.md",
                                        "# 第1章 卷二的开端\n\n正文。\n")])
pf4 = [plat("第1章 开端", volume_name="凡人歌"),
       plat("第1章 卷二的开端", volume_name="逆流")]
# 必须显式给卷列表：不能用「items 里有没有 volume_name」判断是不是多卷。
# 空卷抓不到任何 item，那条判据会把多卷书误判成单卷（见下面空卷那组）。
plan8 = fu.volume_sync_plan(
    vols2, pf4, {}, BOOK,
    platform_volumes=[{"volume_name": "凡人歌"}, {"volume_name": "逆流"}])
v = plan8["volumes"][0]
check("卷名匹配上了", v["name"] == "逆流", v["name"])
check("标题相同 → 不待改写", len(v["changed"]) == 0, str(v["changed"]))
check("不是新增", len(v["new"]) == 0, str(v["new"]))

print("== 空卷：卷在平台上存在，但一个章都没有 ==")
# 这是用户实地遇到的场景：网站上已经建好了卷，但里面没有内容。
# 关键是不能因为「抓不到任何 item」就把多卷书当成单卷——空卷永远抓不到 item。
vols_e, _ = fu.parse_volume_files([
    vfile(tmp, "第九卷 空卷测试.md", "# 第501章 起始\n\n正文。\n")])
plan_e = fu.volume_sync_plan(
    vols_e, [], {}, BOOK,
    platform_volumes=[{"volume_name": "空卷测试", "item_count": 0},
                      {"volume_name": "另一个卷", "item_count": 5}])
ve = plan_e["volumes"][0]
check("空卷被认出「平台上存在」", ve["exists_in_platform"] is True, str(ve["exists_in_platform"]))
check("章算新增", len(ve["new"]) == 1, str(len(ve["new"])))
check("不算缺卷", plan_e["totals"]["missing_volume"] == 0,
      str(plan_e["totals"]))

print("== 平台上没有同名卷 → 明确报缺卷（工具不能建卷） ==")
plan_m = fu.volume_sync_plan(
    vols_e, [], {}, BOOK,
    platform_volumes=[{"volume_name": "完全不相干的卷"}])
vm = plan_m["volumes"][0]
check("认出平台没有这个卷", vm["exists_in_platform"] is False,
      str(vm["exists_in_platform"]))
check("计入 missing_volume", plan_m["totals"]["missing_volume"] == 1,
      str(plan_m["totals"]))
check("列出平台现有卷名", plan_m["platform_volumes"] == ["完全不相干的卷"],
      str(plan_m["platform_volumes"]))

print("== 台账只记真的同步过的章 ==")
ledger2 = {}
fu.update_sync_ledger(ledger2, BOOK, vols, synced_nums=[1])
chs = ledger2[BOOK]["volume_files"][p.name]["chapters"]
check("只记了第1章", list(chs.keys()) == ["1"], str(list(chs.keys())))

print("== 台账坏文件/非对象 → 当空台账，不崩 ==")
bad = tmp / ".volume_sync.json"
bad.write_text("[]", encoding="utf-8")
check("非对象按空处理", fu.load_sync_ledger(bad) == {}, str(fu.load_sync_ledger(bad)))
bad.write_text("{oops", encoding="utf-8")
check("坏 JSON 按空处理", fu.load_sync_ledger(bad) == {})
check("不存在的文件按空处理", fu.load_sync_ledger(tmp / "nope.json") == {})

print("== 原子写能落盘并读回 ==")
ledger3 = {}
fu.update_sync_ledger(ledger3, BOOK, vols)
ok = fu.save_sync_ledger(ledger3, tmp / ".ledger_test.json")
check("保存成功", ok)
check("读回一致", fu.load_sync_ledger(tmp / ".ledger_test.json") == ledger3)

print("== 执行路径必须接收 volume_files（否则整卷会被当成一章发出去） ==")
# 这是实际踩到过的 bug：预览传了 volume_files，但前端启动上传时漏传，
# 于是执行时 _parse_for_run 按「一文件一章」解析——预览显示 100 章，
# 实际只发 1 章，正文还是整卷混在一起的。必须从两头守住。
import sys as _sys
_sys.path.insert(0, str(ROOT / "web" / "bridge"))
import api as _bridge  # noqa: E402

_d = Path(tempfile.mkdtemp())
_vf = _d / "第一卷 凡人歌.md"
_vf.write_text("# 第1章 甲\n\n正文一。\n\n# 第2章 乙\n\n正文二。\n", encoding="utf-8")

_a = _bridge.Api()
_no_vol, _ = _a._parse_for_run({"directory": str(_d)})
_yes_vol, _ = _a._parse_for_run({"directory": str(_d), "volume_files": True})
check("不传时整卷算一章（证明这个开关确实起作用）", len(_no_vol) == 1,
      str(len(_no_vol)))
check("传了才拆成两章", len(_yes_vol) == 2, str(len(_yes_vol)))

# 源码级：前端的 startRun 必须把 mode==='volume' 传成 volume_files
_APP = (ROOT / "web" / "src" / "App.tsx").read_text(encoding="utf-8")
check("前端执行路径传了 volume_files",
      "volume_files: mode === 'volume'" in _APP,
      "startRun 的参数里缺 volume_files，上传会按一文件一章解析")

print()
if FAIL:
    print(f"FAILED {FAIL}")
    sys.exit(1)
print(f"全部通过（{PASS} 断言）")
