# -*- coding: utf-8 -*-
"""Web 适配层必须是「薄壳」：只调核心，不把平台逻辑再写一份。

## 为什么需要这条守卫

``web/bridge/api.py`` 是一层新增的 Python 代码。它的全部价值在于**不复制**
``fanqie_gui.py`` 里那段编排逻辑——平台 selector、URL 模板、重试退避、
排期/审计/重排算法、批处理中止判断，这些都必须原样来自 ``fanqie_upload``。

历史上这个项目几乎所有的 bug 都是「同一段逻辑存在两份，修了一边漏了
另一边」。Web 端最容易重复的就是「开浏览器 → 导航 → 抓数据」这段外壳，
所以这里把它钉住：

1) 不出现平台 URL 字面量（必须用核心的 *_URL_TPL 常量）；
2) 不出现平台 selector / 已注入 JS 的拷贝；
3) 不重新实现重试退避与批处理策略（不出现「跳过失败继续」之类的判断）；
4) 关键动作确实调用了核心的对应函数（否则就是悄悄另起炉灶）。

运行:  python tests/test_web_bridge_thin.py
"""
import re
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent
BRIDGE = ROOT / "web" / "bridge" / "api.py"

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


if not BRIDGE.exists():
    print("web/bridge/api.py 不存在")
    sys.exit(1)

src = BRIDGE.read_text(encoding="utf-8")
# 去掉注释与字符串里的说明文字再扫：注释里提到 selector 是在解释「为什么
# 不在这里写」，不该被当成违规。只保留代码行。
code_lines = []
for ln in src.splitlines():
    s = ln.split("#", 1)[0]
    if s.strip():
        code_lines.append(s)
code = "\n".join(code_lines)


print("== 不得重新定义平台地址 ==")
# URL 必须来自核心常量。裸字符串说明有人把地址抄进了适配层。
for pat in (r'https?://fanqienovel\.com', r'/main/writer/'):
    check(f"没有裸写平台地址 {pat}", not re.search(pat, code),
          re.search(pat, code).group(0) if re.search(pat, code) else "")
for const in ("NEW_CHAPTER_URL_TPL", "CHAPTER_MANAGE_URL_TPL", "BOOK_MANAGE_URL"):
    check(f"使用了核心的 {const}", f"fu.{const}" in code)


print("== 不得拷贝页面选择器 / 注入的 JS ==")
# 核心把 JS 都收成了常量（BOOKS_JS、_FETCH_ITEMS_JS…）。适配层若出现
# querySelector / ProseMirror / arco-pagination 这些字样，就是又抄了一份。
for frag in ("querySelector", "ProseMirror", "arco-pagination",
             "auto-editor-next", "serial-editor-tip"):
    check(f"没有拷贝选择器「{frag}」", frag not in code, frag)


print("== 不得重新实现重试与批处理策略 ==")
# 退避表、连续失败熔断、跳过继续——这些是引擎的判断，适配层出现就是越界。
for frag, label in (
        ("RENAME_BACKOFF", "重试退避"),
        ("consec", "连续失败熔断"),
        ("retry_wait", "重试等待"),
):
    if frag == "RENAME_BACKOFF":
        # 原子写确实要用核心的这两个常量（Windows 换名被占），允许引用，
        # 但不得出现自己算出来的步长字面量。
        check("原子写用核心的重试常量",
              "fu.RENAME_RETRIES" in code or "RENAME_RETRIES" in code)
        continue
    check(f"没有重新实现{label}", frag not in code, frag)


print("== 关键动作确实走核心函数 ==")
# 这些是「漏一章就不可逆」的路径。适配层必须调用引擎的对应实现，
# 否则说明它自己写了一套（那正是当初漏 151 章的那类改动）。
REQUIRED = {
    "run_creation_batch": "发布/草稿批次执行器",
    "run_edit_batch": "修改内容批次执行器",
    "reschedule_on_manage_page": "批量改排期",
    "audit_chapter_positions": "缺口体检算法",
    "compute_schedule": "排期计算",
    "parse_md_files": "章节解析",
    "match_chapters": "修改模式的章节匹配",
    "build_schedule_map": "排期映射",
    "_load_tool_module": "工具模块加载（重排/清草稿）",
}
for name, label in REQUIRED.items():
    check(f"调用了核心的 {name}（{label}）",
          f"fu.{name}" in code or f"fu.{name}(" in code, name)


print("== 不引入 tkinter ==")
# 适配层跑在 pywebview 下，不该把 Tk 拖进来（那头会要求有显示环境）。
# 注释里提到 tkinter 是在解释「为什么要替换 alert」，不算违规——只查
# 真正的 import 语句。
check("没有 import tkinter", not re.search(r"^\s*(import|from)\s+tkinter", code, re.M))


print()
if FAIL:
    print(f"FAILED {FAIL}")
    sys.exit(1)
print(f"全部通过（{PASS} 断言）")
