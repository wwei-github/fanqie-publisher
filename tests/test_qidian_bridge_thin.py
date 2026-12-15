# -*- coding: utf-8 -*-
"""起点 Web 适配层薄壳守卫与前后端接口契约测试（零依赖）。"""
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web" / "bridge"))

FAILED = []


def check(label, cond, detail=""):
    print(("  [PASS] " if cond else "  [FAIL] ") + label + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        FAILED.append(label)


BRIDGE_PATH = ROOT / "web" / "bridge" / "api.py"
API_TS_PATH = ROOT / "web" / "src" / "api.ts"

bridge_src = BRIDGE_PATH.read_text(encoding="utf-8")
code_lines = [ln.split("#", 1)[0] for ln in bridge_src.splitlines() if ln.split("#", 1)[0].strip()]
bridge_code = "\n".join(code_lines)

print("== web/bridge/api.py 不得混入起点平台逻辑/选择器/URL ==")
for forbidden in (
    "write.qq.com",
    "imeSetComposition",
    "insertText",
    "caffeinate",
    "querySelector",
    "tcaptcha",
    "ProseMirror",
):
    check(f"bridge 不含 {forbidden}", forbidden not in bridge_code)

REQUIRED_METHODS = (
    "qidian_save_config",
    "qidian_probe",
    "qidian_start_login",
    "qidian_finish_login",
    "qidian_cancel_login",
    "qidian_refresh_books",
    "qidian_clear_checkpoint",
    "qidian_start_run",
    "qidian_pause_run",
    "qidian_resume_run",
    "qidian_stop_run",
)
api_methods = set(re.findall(r"^\s{4}def ([a-z][a-z0-9_]*)\(", bridge_src, re.M))
api_ts_src = API_TS_PATH.read_text(encoding="utf-8")

print("== bridge 与 api.ts 起点方法一一对应 ==")
for m in REQUIRED_METHODS:
    check(f"bridge 暴露 {m}", m in api_methods)
    parts = m.split("_")
    camel = parts[0] + "".join(p.title() for p in parts[1:])
    check(f"api.ts 封装 {camel}", f"{camel}:" in api_ts_src or f"{camel}(" in api_ts_src)

print("== platforms/qidian 不得重复定义核心函数 ==")
q_defs = set()
for py in sorted((ROOT / "platforms" / "qidian").glob("*.py")):
    tree = ast.parse(py.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            q_defs.add(node.name)

for core_fn in ("get_md_files", "parse_md_file", "compute_schedule", "compress_chapter_nums"):
    check(f"platforms/qidian 未重定义 {core_fn}", core_fn not in q_defs)

print("== Api().get_state()['qidian'] 结构和默认值 ==")
from api import Api  # noqa: E402

st = Api().get_state()
qd = st.get("qidian")
check("get_state() 含 qidian 对象", isinstance(qd, dict))
if isinstance(qd, dict):
    cfg = qd.get("config") or {}
    vocab = qd.get("vocab") or {}
    check("默认手速 60~150", cfg.get("wpm_min") == 60 and cfg.get("wpm_max") == 150)
    check("下发完整 vocab", bool(vocab.get("platformQidian")) and bool(vocab.get("btnStopSave")))
    check("modeSpec 含 3 种模式", len(qd.get("modeSpec") or []) == 3)

if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("全部通过")
