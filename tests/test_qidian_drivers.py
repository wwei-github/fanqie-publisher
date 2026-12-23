# -*- coding: utf-8 -*-
"""起点双驱动与账号态隔离测试（零真实浏览器启动）。"""
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FAILED = []


def check(label, cond, detail=""):
    print(("  [PASS] " if cond else "  [FAIL] ") + label + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        FAILED.append(label)


from platforms.qidian.driver_web import (  # noqa: E402
    QidianWebDriver,
    qidian_auth_path,
    save_qidian_auth_atomic,
    scan_qidian_accounts,
)
from platforms.qidian.driver_electron import (  # noqa: E402
    ElectronCDPDriver,
    create_qidian_driver,
)

with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)

    print("== 账号路径与防路径穿越 ==")
    p_def = qidian_auth_path("", base_dir=base)
    check("空账号返回 .auth_qidian.json", p_def == base / ".auth_qidian.json")

    p_named = qidian_auth_path("主笔小号", base_dir=base)
    check("命名账号返回 .auth_qidian_<name>.json", p_named == base / ".auth_qidian_主笔小号.json")

    p_evil = qidian_auth_path("../../etc/passwd", base_dir=base)
    check("非法字符不会逃逸 base_dir", p_evil.parent == base and ".." not in p_evil.name and "/" not in p_evil.name)

    print("== 原子落盘与 0600 权限及账号扫描 ==")
    save_qidian_auth_atomic({"cookies": [{"name": "sid", "value": "x"}], "origins": []}, p_def)
    save_qidian_auth_atomic({"cookies": [], "origins": []}, p_named)
    check("文件写入成功且无 .tmp 残留",
          p_def.exists() and not p_def.with_name(p_def.name + ".tmp").exists())
    data = json.loads(p_def.read_text(encoding="utf-8"))
    check("JSON 内容完整", data["cookies"][0]["name"] == "sid")
    if os.name == "posix":
        mode = stat.S_IMODE(p_def.stat().st_mode)
        check("登录态权限收紧为 0600", mode == 0o600, oct(mode))

    accts = scan_qidian_accounts(base_dir=base)
    check("扫描账号只列命名账号，排除默认文件", accts == ["主笔小号"], str(accts))

    print("== 驱动工厂 create_qidian_driver 决策 ==")
    d_web = create_qidian_driver({"driver": "web"}, base_dir=base)
    check("driver=web 返回 QidianWebDriver", isinstance(d_web, QidianWebDriver))

    d_ele = create_qidian_driver({"driver": "electron", "cdp_port": 9223}, base_dir=base)
    check("driver=electron 返回 ElectronCDPDriver", isinstance(d_ele, ElectronCDPDriver))

    d_auto_ok = create_qidian_driver({"driver": "auto"}, probe_report={"cdp_ok": True}, base_dir=base)
    check("auto + cdp_ok=True 返回 ElectronCDPDriver", isinstance(d_auto_ok, ElectronCDPDriver))

    d_auto_fb = create_qidian_driver({"driver": "auto"}, probe_report={"cdp_ok": False}, base_dir=base)
    check("auto + cdp_ok=False 降级 QidianWebDriver", isinstance(d_auto_fb, QidianWebDriver))

    d_auto_none = create_qidian_driver({"driver": "auto"}, probe_report=None, base_dir=base)
    check("auto + 无探测报告默认 QidianWebDriver", isinstance(d_auto_none, QidianWebDriver))

if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("全部通过")
