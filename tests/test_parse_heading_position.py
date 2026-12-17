# -*- coding: utf-8 -*-
"""parse_md_file 标题位置语义测试（零依赖：不需要 pytest / 浏览器）。

回归锁定：标题只认文件首行的 "# "。修复前会扫描全文找第一个 "# " 行，
中部出现的 "# 场景X" 之类会被当成标题，且它之前的全部正文被静默丢弃——
发布出去的章节缺前半截。

运行:  python tests/test_parse_heading_position.py
"""
import sys
import tempfile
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


def main():
    d = Path(tempfile.mkdtemp())

    # 1) 中部 "# " 行：之前的正文必须保留，标题取自文件名而非中部行
    fp = d / "010_测试章.md"
    fp.write_text(
        "前半段第一行。\n前半段第二行。\n\n# 场景二\n\n后半段。",
        encoding="utf-8")
    num, title, content = fu.parse_md_file(fp)
    check("中部#行: 前半正文保留", "前半段第一行。" in content,
          f"content={content[:40]!r}")
    check("中部#行: 后半正文保留", "后半段。" in content)
    check("中部#行: 标题取自文件名", title == "测试章", f"title={title!r}")
    check("中部#行: 章节号来自文件名", num == "10", f"num={num!r}")

    # 2) 首行标题：行为不变
    fp2 = d / "a.md"
    fp2.write_text("# 第27章 重新开始\n\n正文。", encoding="utf-8")
    num2, title2, content2 = fu.parse_md_file(fp2)
    check("首行标题: 标题提取", title2 == "重新开始", f"title={title2!r}")
    check("首行标题: 章节号提取", num2 == "27", f"num={num2!r}")
    check("首行标题: 正文不含标题行", content2 == "正文。",
          f"content={content2!r}")

    # 3) 文件开头有空行+标题（read 时 strip，首个非空行即首行）
    fp3 = d / "b.md"
    fp3.write_text("\n\n# 第3章 空行后\n正文3", encoding="utf-8")
    _, title3, content3 = fu.parse_md_file(fp3)
    check("前导空行后的标题仍识别", title3 == "空行后", f"title={title3!r}")
    check("前导空行: 正文正确", content3 == "正文3")

    # 4) 无标题文件：全文为正文（行为不变）
    fp4 = d / "c.md"
    fp4.write_text("纯正文\n第二行", encoding="utf-8")
    _, _, content4 = fu.parse_md_file(fp4)
    check("无标题: 全文保留", content4 == "纯正文\n第二行")

    # 5) 首行 ## 二级 Markdown 标题（真实章文件常见格式）
    fp5 = d / "036_第三十六章 谁填的春字四十二.md"
    fp5.write_text(
        "## 第三十六章 谁填的春字四十二\n\n二月十二日巳时，青河县县衙后堂。",
        encoding="utf-8",
    )
    cnum5, title5, content5 = fu.parse_md_file(fp5)
    check("首行 ## 标题: 章号为 36", cnum5 == "36", f"cnum={cnum5!r}")
    check("首行 ## 标题: 标题不含章前缀", title5 == "谁填的春字四十二", f"title={title5!r}")
    check("首行 ## 标题: 正文不再包含章标题", "第三十六章" not in content5, f"content={content5!r}")
    check("首行 ## 标题: 正文从第一段开始", content5.startswith("二月十二日巳时"), f"content={content5!r}")

    # 6) 首行 ### 三级 Markdown 标题
    fp6 = d / "d.md"
    fp6.write_text("### 第5章 三级标题\n正文内容5", encoding="utf-8")
    cnum6, title6, content6 = fu.parse_md_file(fp6)
    check("首行 ### 标题: 章号为 5", cnum6 == "5", f"cnum={cnum6!r}")
    check("首行 ### 标题: 标题正确", title6 == "三级标题", f"title={title6!r}")
    check("首行 ### 标题: 正文不含标题", content6 == "正文内容5", f"content={content6!r}")

    # 7) 首行纯文本「第X章 ...」（无 # 号）
    fp7 = d / "036_txt.md"
    fp7.write_text("第三十六章 谁填的春字四十二\n\n二月十二日巳时。", encoding="utf-8")
    cnum7, title7, content7 = fu.parse_md_file(fp7)
    check("首行纯文本章标题: 章号为 36", cnum7 == "36", f"cnum={cnum7!r}")
    check("首行纯文本章标题: 标题正确", title7 == "谁填的春字四十二", f"title={title7!r}")
    check("首行纯文本章标题: 正文不含章标题", "第三十六章" not in content7, f"content={content7!r}")

    # 8) 首行是带「第X章」的叙事长句/句号结尾句子：不得误删为标题
    fp8 = d / "001_narrative.md"
    fp8.write_text("第一章的故事早就结束了，那是十年前的冬天。\n第二段正文。", encoding="utf-8")
    _, _, content8 = fu.parse_md_file(fp8)
    check("首行叙事句: 保留在正文中", content8.startswith("第一章的故事早就结束了"), f"content={content8!r}")

    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
