# -*- coding: utf-8 -*-
"""上传前过滤：平台上已有的章不再重发（立即发布 / 存草稿 / 定时发布）。

## 守的是什么（2026-12 用户要求）

「立即发布和存草稿，对于已经发布过和已经存过草稿的章节自动过滤掉」。

这不是省事，是防事故：**新建章只能追加到卷尾**，所以同一批文件重跑一次，
多出来的是一整套**新位置**的重复章，不是覆盖原来那章。读者会看到同一章出现
两次，而 3 天移动窗口一过连删都删不掉（AGENTS.md 第 1 条）。

所以：
1) 平台上（按标题里的章号）已有的章必须剔掉；
2) 存草稿模式还要看草稿箱——而且**已发布的章也算「已经有了」**；
3) **取不到平台现状时必须中止**，不能当成「平台上什么都没有」全发一遍。
   「这次问不出来」不等于「平台确实没有」——这条是整个仓库反复踩的坑；
4) 排期必须跟着留下的章一起裁剪，但**不能向前压缩**：被跳过那几章的日期
   不能被后面的章占用，否则新章会插到已排好的队列前面（2026-10-10 事故）。

运行: python tests/test_skip_already_uploaded.py
"""
import asyncio
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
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


ITEMS = [
    {"title": "第1章 开端", "display_status": 1},
    {"title": "第2章 转折", "display_status": 10},
    {"title": "番外 作者的话"},          # 没有章号：不参与判等
]
DRAFTS = [{"title": "第3章 收束"}, {"title": "第5章 草稿里的"}]
PARSED = [("1", "开端", "正文一"), ("2", "转折", "正文二"),
          ("3", "收束", "正文三"), ("4", "新的", "正文四")]

print("== 平台章节 → 已有章号（只看标题里的章号） ==")
nums = fu.already_uploaded_nums(ITEMS)
check("认出已发布的第1章", 1 in nums, sorted(nums))
check("认出排期中的第2章", 2 in nums, sorted(nums))
check("没章号的番外不参与判等", None not in nums, sorted(nums))
check("草稿默认不算（立即发布/定时口径）", nums == {1, 2}, sorted(nums))

print("== 存草稿口径：草稿箱与已发布的章都算「已经有了」 ==")
nums_d = fu.already_uploaded_nums(ITEMS, DRAFTS, include_drafts=True)
check("草稿箱里的第3章算已有", 3 in nums_d, sorted(nums_d))
check("已发布的第1章也算（不再存一份重复草稿）", 1 in nums_d, sorted(nums_d))
check("四章都认出来了", nums_d == {1, 2, 3, 5}, sorted(nums_d))

print("== 剔除：只发平台上没有的章 ==")
# 立即发布口径**不看草稿箱**：第3章只在草稿箱里、平台上没有，就该照常发。
kept, sched, skipped, idx = fu.split_existing(
    PARSED, None, fu.already_uploaded_nums(ITEMS))
check("剩下第3、4章（平台上都还没有）",
      [p[0] for p in kept] == ["3", "4"], [p[0] for p in kept])
check("跳过第1、2章", [p[0] for p in skipped] == ["1", "2"],
      [p[0] for p in skipped])
check("keep_idx 指向原列表下标（供裁剪 files）", idx == [2, 3], idx)

print("== 存草稿口径下，草稿箱里已有的第3章也要剔掉 ==")
kept_d, _, skipped_d, idx_d = fu.split_existing(
    PARSED, None, fu.already_uploaded_nums(ITEMS, DRAFTS,
                                           include_drafts=True))
check("只剩第4章", [p[0] for p in kept_d] == ["4"], [p[0] for p in kept_d])
check("跳过 1/2/3", [p[0] for p in skipped_d] == ["1", "2", "3"],
      [p[0] for p in skipped_d])

print("== 排期跟着裁剪，但**不向前压缩** ==")
# 第1、3 章已在平台上：它们的 d1 / d3 不能被第2、4 章占用。
# 压缩会让新章挤进已排好的队列前面（2026-10-10 那次续排事故）。
sched_in = [("2026-01-01", "08:00"), ("2026-01-02", "08:00"),
            ("2026-01-03", "08:00"), ("2026-01-04", "08:00")]
kept2, sched2, skipped2, idx2 = fu.split_existing(
    PARSED, sched_in, {1, 3})
check("留下的章是第2、4章", [p[0] for p in kept2] == ["2", "4"],
      [p[0] for p in kept2])
check("排期取各自原来的槽，不往前挪",
      sched2 == [("2026-01-02", "08:00"), ("2026-01-04", "08:00")], sched2)
check("排期与章节等长", len(sched2) == len(kept2), (len(sched2), len(kept2)))

print("== 不排期时 schedule 保持 None（不要凭空造一个） ==")
_, s_none, _, _ = fu.split_existing(PARSED, None, {1})
check("无排期仍是 None", s_none is None, s_none)

print("== 没有可跳过的章时不改任何东西 ==")
kept3, sched3, skipped3, idx3 = fu.split_existing(PARSED, sched_in, set())
check("全部留下", len(kept3) == 4, len(kept3))
check("排期原样", sched3 == sched_in)
check("跳过为空", skipped3 == [])
check("下标是 0..n-1", idx3 == [0, 1, 2, 3], idx3)

print("== 「跳过 N 章」那句话说清是哪几章 ==")
line = fu.skipped_existing_message(
    [("1", "", ""), ("2", "", ""), ("3", "", "")], is_draft=False)
check("报告已发布口径", "已在平台上" in line, line)
check("带章数", "3 章" in line, line)
check("带压缩后的章号（可直接粘贴筛选）", "1-3" in line, line)
line_d = fu.skipped_existing_message([("3", "", "")], is_draft=True)
check("存草稿口径说的是草稿箱", "草稿箱" in line_d, line_d)
check("没跳过就返回空串（报告不摆零值）",
      fu.skipped_existing_message([], is_draft=False) == "")

print("== 取不到平台现状 → 抛 SnapshotUnavailable，绝不返回空集合 ==")
# 「这次问不出来」不等于「平台确实没有」——当成空的后果是整批重发一遍。
check("有专门的异常类型", issubclass(fu.SnapshotUnavailable, RuntimeError))


class BoomPage:
    url = "https://example.invalid/"
    closed = False

    def on(self, *a, **k):
        pass

    def remove_listener(self, *a, **k):
        pass

    async def evaluate(self, *a, **k):
        raise RuntimeError("网络挂了")


def _run(coro):
    try:
        return asyncio.run(coro)
    except Exception as e:
        return e


err = _run(fu.filter_already_uploaded("b1", PARSED, is_draft=False,
                                      page=BoomPage()))
check("读章节列表失败 → 抛 SnapshotUnavailable",
      isinstance(err, fu.SnapshotUnavailable), repr(err))
check("异常里带得上原因", isinstance(err, Exception) and "读取平台章节列表失败" in str(err),
      repr(err))


class EmptyPage:
    """平台上确实什么都没有：过滤结果应为「全部留下」。"""
    url = "https://example.invalid/"
    closed = False

    def on(self, *a, **k):
        pass

    def remove_listener(self, *a, **k):
        pass

    async def evaluate(self, *a, **k):
        return None


def _patch_fetch(items, drafts=(), draft_error=None):
    async def _items(page, book_id):
        return items, None, []

    async def _drafts(page, book_id):
        if draft_error:
            raise RuntimeError(draft_error)
        return list(drafts), len(drafts)
    fu.fetch_chapter_items = _items
    fu.fetch_draft_list = _drafts


_orig_items, _orig_drafts = fu.fetch_chapter_items, fu.fetch_draft_list
try:
    _patch_fetch([])
    out = _run(fu.filter_already_uploaded("b1", PARSED, is_draft=False,
                                          page=EmptyPage()))
    check("平台为空 → 全部留下",
          isinstance(out, tuple) and len(out[0]) == 4, out)

    _patch_fetch([{"title": "第4章 新的"}])
    out = _run(fu.filter_already_uploaded("b1", PARSED, is_draft=False,
                                          page=EmptyPage()))
    check("平台上只有第4章 → 剔掉它",
          [p[0] for p in out[0]] == ["1", "2", "3"], [p[0] for p in out[0]])

    # 存草稿模式：草稿箱读不到 = 无从判断，必须中止
    _patch_fetch([], draft_error="draft_list 抓不到")
    err = _run(fu.filter_already_uploaded("b1", PARSED, is_draft=True,
                                          page=EmptyPage()))
    check("存草稿模式读不到草稿箱 → 中止", isinstance(err, fu.SnapshotUnavailable),
          repr(err))
    # 立即发布模式不依赖草稿箱：读不到也不该中止
    err = _run(fu.filter_already_uploaded("b1", PARSED, is_draft=False,
                                          page=EmptyPage()))
    check("立即发布模式不因草稿箱失败而中止",
          isinstance(err, tuple), repr(err))
    check("章节列表为空 → 全部留下", err and len(err[0]) == 4, repr(err))
finally:
    fu.fetch_chapter_items, fu.fetch_draft_list = _orig_items, _orig_drafts

print("== 三个入口都接上了同一份判定（GUI / CLI / Web） ==")
# AGENTS.md：同一个能力不要写两遍。过滤若只在某一个入口做，用户从另一个
# 入口重跑同一批，照样会多出一整套重复章。
ROOT = Path(__file__).resolve().parent.parent
CORE = (ROOT / "fanqie_upload.py").read_text(encoding="utf-8")
GUI = (ROOT / "fanqie_gui.py").read_text(encoding="utf-8")
BRIDGE = (ROOT / "web" / "bridge" / "api.py").read_text(encoding="utf-8")

check("核心有 filter_already_uploaded", "async def filter_already_uploaded(" in CORE)
check("CLI 调用了它", "await filter_already_uploaded(" in CORE)
check("GUI 调用了它", "await filter_already_uploaded(" in GUI)
check("Web 调用了它", "await fu.filter_already_uploaded(" in BRIDGE)
check("三处都在 run_creation_batch 之前",
      CORE.find("await filter_already_uploaded(") < CORE.find("await run_creation_batch("),
      "CLI 的过滤必须在执行器之前")
check("GUI 的过滤也在执行器之前",
      GUI.find("await filter_already_uploaded(") < GUI.find("await run_creation_batch("))
check("Web 的过滤也在执行器之前",
      BRIDGE.find("await fu.filter_already_uploaded(")
      < BRIDGE.find("await fu.run_creation_batch("))
check("三个入口都把过滤后的列表交给执行器",
      "run_creation_batch(\n                        page, parsed_f," in GUI
      or "page, parsed_f," in GUI, "GUI 仍在发未过滤的 parsed")
check("存草稿模式把草稿箱也算进去",
      GUI.count("is_draft=is_draft_mode") >= 1
      and BRIDGE.count("is_draft=is_draft_mode") >= 1
      and CORE.count("is_draft=is_draft_mode") >= 1)
check("取不到现状时三个入口都中止（不当成空）",
      "SnapshotUnavailable" in CORE and "SnapshotUnavailable" in GUI
      and "fu.SnapshotUnavailable" in BRIDGE)

print()
if FAIL:
    print(f"FAILED {FAIL}")
    sys.exit(1)
print(f"全部通过（{PASS} 断言）")
