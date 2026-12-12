# -*- coding: utf-8 -*-
"""卷文件解析：一个文件 = 一整卷，文件内按 `# 第N章 标题` 分行。

## 守的是什么

新增了一条与 `parse_md_file`（一文件一章）**并存**的解析路径。两者必须同时
成立，因为单章文件的 `files ↔ parsed` 下标对齐被 GUI / CLI / web bridge /
remap / keep_ahead 多处硬依赖。

最要紧的三条不变量：
1) **正文中部的 `# 场景二` 不能被切成新章** —— 与单章文件的既有契约一致
   （tests/test_parse_heading_position.py:39-49 锁的是同一件事）。切错了
   读者会看到一章被劈成几截。
2) **卷首语不能丢** —— 首个 `# 第N章` 之前的内容并进第一章开头。这个项目
   在「正文被悄悄丢一截」上栽过。
3) 章号与标题复用现有函数，中文数字、前导零都要认。

运行:  python tests/test_volume_parse.py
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


def write(d: Path, name: str, text: str) -> Path:
    p = d / name
    p.write_text(text, encoding="utf-8")
    return p


tmp = Path(tempfile.mkdtemp())

print("== 卷名：去掉「第N卷」前缀，保留其余文字 ==")
cases = [
    ("第一卷 凡人歌.md", "凡人歌"),
    ("第二卷 逆流.md", "逆流"),
    ("第3卷 归途.md", "归途"),
    ("第一卷.md", "第一卷"),        # 去完为空 → 退回完整主干，不能让卷没名字
    ("凡人歌.md", "凡人歌"),
]
for fn, want in cases:
    got = fu.volume_name_from_path(Path(fn))
    check(f"{fn} → {want}", got == want, f"实际 {got!r}")

print("== 基本拆分 ==")
p = write(tmp, "第一卷 凡人歌.md", """卷首语：开篇说明。

# 第101章 逆流而上

正文一。

# 第102章 转折

正文二。
""")
vol, items, probs = fu.parse_volume_file(p)
check("卷名", vol == "凡人歌", vol)
check("拆成 2 章", len(items) == 2, str(len(items)))
check("章号", [i[0] for i in items] == ["101", "102"], str([i[0] for i in items]))
check("标题", [i[1] for i in items] == ["逆流而上", "转折"], str([i[1] for i in items]))
check("第一章正文含卷首语", "卷首语" in items[0][2])
check("第一章正文含自己的内容", "正文一" in items[0][2])
check("卷首语不会跑到第二章", "卷首语" not in items[1][2])
check("有卷首语的提示", any("卷首" in x for x in probs), str(probs))

print("== 真实卷文件：`#` 是卷名/篇名，`##` 才是章（2026-12 实测） ==")
# 用户的实际文件长这样。旧规则只认 `# `，结果整卷 13152 行被当成 1 章，
# 而 `# 雪柳旧事篇` 还会被误判成章。必须按「标题文字里有没有章号」判断，
# 而不是按标题级别。
p_real = write(tmp, "第八卷 真实结构.md", """# 《某书》 第八卷（第1—3章）

# 上篇名

## 第一章 开端

正文一。

## 第二章 转折

正文二。

### 场景二

这是正文里的小节标题，认不出章号，不该切章。

## 第三章 收束

正文三。
""")
_, items_r, probs_r = fu.parse_volume_file(p_real)
check("按 ## 拆出 3 章", len(items_r) == 3, str(len(items_r)))
check("章号 1,2,3", [i[0] for i in items_r] == ["1", "2", "3"],
      str([i[0] for i in items_r]))
check("标题正确", items_r[0][1] == "开端", items_r[0][1])
check("`# 上篇名` 没被当成章", all(i[1] != "上篇名" for i in items_r))
check("`### 场景二` 留在正文里", "场景二" in items_r[1][2], items_r[1][2][:40])
check("卷名/篇名这类标题行不进正文",
      "# 《某书》" not in items_r[0][2] and "# 上篇名" not in items_r[0][2],
      items_r[0][2][:60])

print("== 标题行只有章号 → 标题为空，不能是「第61章」本身（2026-12 实测） ==")
# 作者常拿 `## 第61章` 占位（先定章号、标题后补）。旧写法剥完前缀为空后
# 退回 heading_text，「标题」就成了「第61章」；按卷更新把它写进标题框，
# 平台上变成「第61章 第61章」。空标题才是对的语义：平台只显示章号。
p_bare = write(tmp, "第十卷 只有章号.md", """## 第61章

正文甲。

## 第62章 有标题

正文乙。
""")
_, items_b, probs_b = fu.parse_volume_file(p_bare)
check("只有章号 → 标题为空", items_b[0][1] == "", repr(items_b[0][1]))
check("不是「第61章」自己", items_b[0][1] != "第61章", repr(items_b[0][1]))
check("正常章节不受影响", items_b[1][1] == "有标题", items_b[1][1])
check("有提示让人知道标题缺了",
      any("没有标题文字" in x for x in probs_b), str(probs_b))

print("== 正文中的 `#` 不得被当成新章（核心不变量） ==")
p2 = write(tmp, "第二卷 逆流.md", """# 第201章 出发

第一段。

# 场景二

这是正文里的场景标记。

# 又是一段

仍在正文里。
""")
_, items2, _ = fu.parse_volume_file(p2)
check("只切出 1 章", len(items2) == 1, str(len(items2)))
check("正文保留 `# 场景二`", "场景二" in items2[0][2])
check("正文保留后面的 `# 又是一段`", "又是一段" in items2[0][2])

print("== 中文数字与带分隔符的章号 ==")
p3 = write(tmp, "第三卷 归途.md", """# 第一百零三章 归途

正文。
""")
_, items3, _ = fu.parse_volume_file(p3)
check("中文数字章号识别", items3 and items3[0][0] == "103", str(items3[:1]))
check("中文数字标题去前缀", items3 and items3[0][1] == "归途", str(items3[:1][0][1] if items3 else ""))

p4 = write(tmp, "第四卷 测试.md", """# 第 7 章 带空格

正文。
""")
_, items4, _ = fu.parse_volume_file(p4)
check("「第 7 章」识别", items4 and items4[0][0] == "7", str(items4[:1]))

print("== 没有 `# 第N章` 的文件：整份按一章，且明确告警 ==")
p5 = write(tmp, "第五卷 散章.md", "只有正文，没有章节标题。\n\n第二段。\n")
vol5, items5, probs5 = fu.parse_volume_file(p5)
check("仍产出 1 章", len(items5) == 1, str(len(items5)))
check("正文完整", "只有正文" in items5[0][2] and "第二段" in items5[0][2])
check("有一条明确告警", any("没找到任何" in x for x in probs5), str(probs5))

print("== 重复章号 / 倒序章号要报出来 ==")
p6 = write(tmp, "第六卷 重复.md", """# 第301章 甲

正文。

# 第301章 乙

正文重复。
""")
_, items6, probs6 = fu.parse_volume_file(p6)
check("重复章号有告警", any("重复" in x for x in probs6), str(probs6))

p7 = write(tmp, "第七卷 倒序.md", """# 第402章 后

正文。

# 第401章 前

正文。
""")
_, _, probs7 = fu.parse_volume_file(p7)
check("倒序章号有告警", any("递增" in x for x in probs7), str(probs7))

print("== 多文件：按传入顺序，坏文件不中断 ==")
d2 = Path(tempfile.mkdtemp())
write(d2, "第一卷 甲.md", "# 第1章 一\n\n正文\n")
write(d2, "第二卷 乙.md", "# 第2章 二\n\n正文\n")
files = sorted(d2.glob("*.md"), key=fu.natural_sort_key)
vols, probs = fu.parse_volume_files(files)
check("两个卷", len(vols) == 2, str(len(vols)))
check("顺序正确", [v["name"] for v in vols] == ["甲", "乙"], str([v["name"] for v in vols]))
check("每卷带 items", all(v["items"] for v in vols))

missing = d2 / "不存在的卷.md"
vols2, probs2 = fu.parse_volume_files([missing])
check("读不到的文件不崩", vols2 == [], str(vols2))
check("读不到有告警", any("无法读取" in x for x in probs2), str(probs2))

print("== natural_sort_key 对卷文件名按数值排 ==")
names = ["第十卷 x.md", "第二卷 y.md", "第一卷 z.md"]
ordered = [p.name for p in sorted([Path(n) for n in names], key=fu.natural_sort_key)]
check("第一卷 < 第二卷 < 第十卷",
      ordered == ["第一卷 z.md", "第二卷 y.md", "第十卷 x.md"], str(ordered))

print()
if FAIL:
    print(f"FAILED {FAIL}")
    sys.exit(1)
print(f"全部通过（{PASS} 断言）")
