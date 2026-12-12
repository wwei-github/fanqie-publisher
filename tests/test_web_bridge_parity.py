# -*- coding: utf-8 -*-
"""Tk 界面的能力，Web 界面也得有——两个入口不能给出不同的账。

## 为什么需要这条守卫

``tests/test_entrypoint_parity.py`` 守住的是「CLI 有的能力 GUI 也得有」。
换成 WebView 界面之后，同一条约定多了一个入口：用户在 Tk 版能做的事，
Web 版不能悄悄没有——尤其是**失败之后怎么补救**那几条（体检 / 修复排期 /
重排 / 清草稿），它们正是判断「出没出事、要不要动手」的入口。

这里检查两件事：
1) GUI 里那几组能力，`web/bridge/api.py` 都有对应的方法；
2) 前端（web/src）确实调用了这些方法——后端有但界面没接，等于没有。

运行:  python tests/test_web_bridge_parity.py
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
SRC = ROOT / "web" / "src"

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


bridge_src = BRIDGE.read_text(encoding="utf-8")
# bridge 暴露给前端的公开方法（类里不以 _ 开头的 def）
api_methods = set(re.findall(r"^\s{4}def ([a-z][a-z0-9_]*)\(", bridge_src, re.M))

client_src = "\n".join(
    p.read_text(encoding="utf-8") for p in SRC.rglob("*.ts*")
)

print("== GUI 的能力，bridge 都得有对应方法 ==")
# (能力说明, bridge 方法名)
CAPABILITIES = [
    ("登录 / 新建账号", "start_login", "finish_login"),
    ("切换账号", "switch_account"),
    ("刷新作品列表", "refresh_books"),
    ("选章节文件夹", "pick_directory"),
    ("扫描/解析章节预览", "scan_chapters"),
    ("卷同步核对（只读）", "volume_sync"),
    ("按卷更新（改写）", "volume_update"),
    ("排期预览", "preview_schedule"),
    ("抓平台章节列表", "fetch_platform_chapters"),
    ("缺口体检", "run_audit"),
    ("修复排期（预览）", "plan_fix_schedule"),
    ("修复排期（执行）", "apply_fix_schedule"),
    ("章节重排", "run_remap"),
    ("清空草稿箱（查草稿）", "survey_drafts"),
    ("清空草稿箱（执行）", "run_clean_drafts"),
    ("发布/草稿/修改/改排期", "start_run"),
    ("停止任务", "cancel_run"),
    ("导出日志", "export_log"),
    ("界面状态持久化", "save_ui_state", "save_config"),
]
for cap in CAPABILITIES:
    label, names = cap[0], cap[1:]
    missing = [n for n in names if n not in api_methods]
    check(f"{label}", not missing, f"缺 {missing}")

print("== 前端确实调用了这些方法（后端有、界面没接 = 没有） ==")
# api.ts 里的 bridge 封装是前端唯一出口，按名字查。
API_TS = (SRC / "api.ts").read_text(encoding="utf-8")
for cap in CAPABILITIES:
    label = cap[0]
    names = cap[1:]
    # camelCase 方法名，如 start_login -> startLogin
    camel = []
    for n in names:
        parts = n.split("_")
        camel.append(parts[0] + "".join(p.title() for p in parts[1:]))
    missing = [c for c in camel if f"{c}:" not in API_TS and f"{c}(" not in API_TS]
    check(f"前端接了「{label}」", not missing, f"api.ts 缺 {missing}")

print("== 四颗维护按钮都接上了真实动作 ==")
APP = (SRC / "App.tsx").read_text(encoding="utf-8")
for fn, label in (
        ("doAudit", "检查缺口"),
        ("doFixSchedule", "修复排期"),
        ("doRemap", "章节重排"),
        ("doCleanDrafts", "清空草稿箱"),
):
    check(f"{label} 有处理函数 {fn}", f"const {fn} = useCallback(" in APP)
    check(f"{label} 按钮绑定了 {fn}", f"onClick={{() => void {fn}()}}" in APP)

print("== 危险动作都有二次确认 ==")
# 「默认预览/干跑、确认后才写」是这套工具的核心约定。四个维护动作里，
# 三个写平台的都必须过 Modal.confirm；体检是只读，不需要。
# 按卷更新也在内：它改写的是**已发布**章节，改完要重新过审、读者可能收到
# 更新，且没有撤销按钮——比三个维护按钮更该有二次确认。
for label in ("doFixSchedule", "doRemap", "doCleanDrafts", "doVolumeUpdate"):
    start = APP.find(f"const {label} = useCallback(")
    check(f"{label} 存在", start >= 0)
    if start < 0:
        continue
    # 取这个函数体到下一个 useCallback 之前
    nxt = APP.find("const do", start + 10)
    body = APP[start: nxt if nxt > 0 else len(APP)]
    check(f"{label} 有确认框", "Modal.confirm(" in body)

print()
if FAIL:
    print(f"FAILED {FAIL}")
    sys.exit(1)
print(f"全部通过（{PASS} 断言）")
