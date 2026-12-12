# -*- coding: utf-8 -*-
"""按卷更新：把本地某卷里有改动的章改写回平台。

## 守的是什么

「按卷更新」只做**改写**，不做新增——因为平台的新建章只能进当前选中的卷，
而这里处理的是已存在的章。两者混在一起会造成：本该改写的没改、本该新增的
落错卷。

核心不变量：
1. 只取 changed，不碰 same / unknown / new；
2. 构造出的 matched 必须带 **editUrl**——否则 run_edit_batch 会把每一章都
   当成「不可编辑」跳过，看着像成功、其实一个字没改（这是最容易静默失效的点）；
3. 默认干跑（run=False 不写平台）；
4. 台账只记**真改写成功**的章，否则下次会被误判成「未变」。

运行:  python tests/test_volume_update.py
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


tmp = Path(tempfile.mkdtemp())
vfile = tmp / "第二卷 百道炼长生.md"
vfile.write_text(
    "# 第61章 甲\n\n正文甲。\n\n# 第62章 乙\n\n正文乙。\n\n# 第63章 丙\n\n正文丙。\n",
    encoding="utf-8")
vols, _ = fu.parse_volume_files([vfile])
BOOK = "b1"
NAME = "百道炼长生"

print("== 平台章 item（fetch_chapter_items 的原始形状，没有 editUrl） ==")
# 61 标题不同 → 待改写
# 62 标题相同 → 未变 / 未比对
# 63 平台没有   → 新增
platform = [
    {"title": "第61章 旧标题", "item_id": "111", "index": 10001,
     "display_status": 10, "volume_name": "百道炼长生"},
    {"title": "第62章 乙", "item_id": "222", "index": 10002,
     "display_status": 10, "volume_name": "百道炼长生"},
]

plan = fu.volume_sync_plan(vols, platform, {}, BOOK,
                           platform_volumes=[{"volume_name": "百道炼长生"}])
v = plan["volumes"][0]
check("1 章待改写", len(v["changed"]) == 1, str(len(v["changed"])))
check("1 章新增", len(v["new"]) == 1, str(len(v["new"])))
check("待改写是第 61 章", v["changed"][0]["num"] == 61,
      str([e["num"] for e in v["changed"]]))

print("== 默认整卷强制更新（用户反馈「一直提示没有内容需要更新」） ==")
# 章节接口没有正文字段，「只改正文没改标题」的修改靠标题永远判断不出来，
# 于是全被判成「未变」。用户要的是「强制全部更新」，所以默认 force_all。
plan_all = fu.volume_sync_plan(vols, platform, {}, BOOK,
                               platform_volumes=[{"volume_name": "百道炼长生"}],
                               force_all=True)
va = plan_all["volumes"][0]
check("force_all：平台上有的章全部进 changed",
      len(va["changed"]) == 2, str(len(va["changed"])))
check("force_all：标题相同也照改",
      {e["num"] for e in va["changed"]} == {61, 62},
      str([e["num"] for e in va["changed"]]))
check("force_all：平台上没有的仍算新增",
      len(va["new"]) == 1, str(len(va["new"])))
matched_all = fu.volume_update_matched(plan_all, NAME, vols, BOOK)
check("force_all 构造出 2 条改写", len(matched_all) == 2, str(len(matched_all)))

print("== 台账不能挡住强制更新 ==")
led_all = {}
fu.update_sync_ledger(led_all, BOOK, vols)      # 先记账：所有章都「已同步」
plan_again = fu.volume_sync_plan(vols, platform, led_all, BOOK,
                                 platform_volumes=[{"volume_name": NAME}],
                                 force_all=True)
check("记过账也照样进 changed（force_all 不看台账）",
      len(plan_again["volumes"][0]["changed"]) == 2,
      str(len(plan_again["volumes"][0]["changed"])))
plan_ledger = fu.volume_sync_plan(vols, platform, led_all, BOOK,
                                  platform_volumes=[{"volume_name": NAME}])
check("非 force_all 时台账才会跳过", len(plan_ledger["volumes"][0]["changed"]) == 0,
      str(len(plan_ledger["volumes"][0]["changed"])))

print("== 构造 matched：必须补上 editUrl ==")
matched = fu.volume_update_matched(plan, NAME, vols, BOOK)
check("只构造 1 条（只取 changed）", len(matched) == 1, str(len(matched)))
if matched:
    idx, plat, num, title, content = matched[0]
    check("章号正确", num == 61, str(num))
    check("标题来自本地", title == "甲", title)
    check("正文来自本地", content == "正文甲。", content)
    check("**有 editUrl**（否则会被当成不可编辑静默跳过）",
          bool(plat.get("editUrl")), str(plat)[:80])

print("== 行结构不能被二次转换（会让 editUrl 变 None） ==")
# 2026-12 用户实测事故：按卷更新报告「成功 0 失败 0 跳过 N」，
# 看着像跑完了，实际一个字没改。
# 根因：单卷取数返回的是**已转换好的行**（有 editUrl、没有 item_id），
# volume_update_matched 又对它调了一次 api_items_to_rows——那个函数读
# item_id，行结构里没有，于是 editUrl 被抹成 None，每章都被当成
# 「不可编辑」跳过。
rows_shape = [{"title": "第61章 旧标题", "chapterNum": 61,
               "editUrl": "/main/writer/1/publish/9/?enter_from=modifychapter",
               "status": "已发布", "display_status": 1,
               "cant_modify_reason": "", "pos": 1, "rowIndex": 0}]
plan_rows = fu.volume_sync_plan(vols, rows_shape, {}, BOOK, force_all=True)
m_rows = fu.volume_update_matched(plan_rows, NAME, vols, BOOK)
check("行结构也能构造出 matched", len(m_rows) == 1, str(len(m_rows)))
if m_rows:
    check("editUrl 没有被二次转换抹掉",
          bool(m_rows[0][1].get("editUrl")), str(m_rows[0][1])[:100])

print("== 标题判等：括注后缀算同一章，改短必须算不同（2026-12 用户提问） ==")
# 用户问「按卷更新时章节名要不要一起更新」。查下来标题确实一路传到编辑器，
# 但判等这里有个洞：旧实现用 `本地标题 in 平台标题` 兜底，于是
#
#   平台「第61章 开端前传」（旧的、长的） / 本地「第61章 开端」（刚改短）
#
# 被判成「未变」——`--only-changed` 下这一章永远改不掉，用户看到的就是
# 「标题更新了但平台没变」。只剥尾部括注，不做无界包含。
_tm = [
    ("第61章 甲", "甲", True),
    ("第61章甲", "甲", True),
    ("第61章 开端（修）", "开端", True),        # 括注后缀：同一章
    ("第61章 开端【重修】", "开端", True),
    ("第61章 开端 [修订]", "开端", True),
    ("第61章 开端前传", "开端", False),        # 本地改短：必须能发出去
    ("第61章 开端 修订版", "开端", False),     # 无界「包含」已移除
    ("第61章 开端（修）后传", "开端", False),  # 只认尾部括注
]
for _pt, _lt, _want in _tm:
    check(f"「{_pt}」vs「{_lt}」= {_want}",
          fu._platform_title_matches(_pt, _lt) is _want,
          f"got={fu._platform_title_matches(_pt, _lt)}")

print("== 只改标题、正文没动 → 在 --only-changed 口径下也要进待改写 ==")
_t = Path(tempfile.mkdtemp())
_tf = _t / "第一卷 改标题.md"
_tf.write_text("# 第61章 开端\n\n正文甲。\n", encoding="utf-8")
_tv, _ = fu.parse_volume_files([_tf])
# 平台上是改短之前的旧标题（比本地长）
_plat = [{"title": "第61章 开端前传", "item_id": "9", "display_status": 1,
          "volume_name": "改标题"}]
_plan = fu.volume_sync_plan(_tv, _plat, {}, BOOK,
                            platform_volumes=[{"volume_name": "改标题"}])
check("标题改短 → 进待改写（旧实现会判成未变）",
      len(_plan["volumes"][0]["changed"]) == 1,
      str(_plan["volumes"][0]["changed"]))
_m = fu.volume_update_matched(_plan, "改标题", _tv, BOOK)
check("构造出的 matched 带的是新标题", _m and _m[0][3] == "开端",
      str(_m[0][3] if _m else None))

print("== 卷名对不上时返回空，不瞎猜 ==")
check("卷名不符 → 空列表",
      fu.volume_update_matched(plan, "不存在的卷", vols, BOOK) == [])

print("== 没有待改写时也是空 ==")
plan2 = fu.volume_sync_plan(vols, [platform[1]], {}, BOOK,
                            platform_volumes=[{"volume_name": NAME}])
# 61/63 变成新增，62 未变 → changed 为空
check("无 changed", not (plan2["volumes"][0]["changed"] or []),
      str(plan2["volumes"][0]["changed"]))
check("构造结果为空", fu.volume_update_matched(plan2, NAME, vols, BOOK) == [])

print("== 默认干跑：run_update 不带 run 时不得碰平台 ==")
src = (ROOT / "fanqie_upload.py").read_text(encoding="utf-8")
check("run=False 提前返回", "if not run:" in src and "base[\"dryRun\"]" in src)
check("CLI 默认不加 --run 就只预览",
      'vu.add_argument("--run", action="store_true"' in src)
check("预览时说明会重新过审", "会重新过审" in src)

print("== 台账只记真改写成功的章 ==")
led = {}
fu.update_sync_ledger(led, BOOK, vols, synced_nums=[61])
chs = led[BOOK]["volume_files"][vfile.name]["chapters"]
check("只记第 61 章", list(chs.keys()) == ["61"], str(list(chs.keys())))
check("没把未改的章记进去（否则下次误判成未变）",
      "62" not in chs and "63" not in chs)

print()
if FAIL:
    print(f"FAILED {FAIL}")
    sys.exit(1)
print(f"全部通过（{PASS} 断言）")
