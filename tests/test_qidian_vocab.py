# -*- coding: utf-8 -*-
"""起点词表、默认配置与参数规范化测试（零依赖）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FAILED = []


def check(label, cond, detail=""):
    print(("  [PASS] " if cond else "  [FAIL] ") + label + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        FAILED.append(label)


from platforms.qidian.vocab import (  # noqa: E402
    QIDIAN_AUTH_FILE_PREFIX,
    QIDIAN_CHECKPOINT_FILE_NAME,
    QIDIAN_DEFAULT_CONFIG,
    QIDIAN_MODE_SPEC,
    QIDIAN_VOCAB,
    QIDIAN_WEB_URL,
    TYPO_RATE_MAX,
    TYPO_RATE_MIN,
    WPM_MAX_BOUND,
    WPM_MIN_BOUND,
    normalize_qidian_config,
)

print("== 默认配置与常量 ==")
check("WEB URL 指向 write.qq.com", QIDIAN_WEB_URL == "https://write.qq.com/")
check("断点文件名正确", QIDIAN_CHECKPOINT_FILE_NAME == ".qidian_checkpoint.json")
check("登录前缀隔离", QIDIAN_AUTH_FILE_PREFIX == ".auth_qidian")
check("默认手速 60~150", QIDIAN_DEFAULT_CONFIG["wpm_min"] == 60 and QIDIAN_DEFAULT_CONFIG["wpm_max"] == 150)
check("默认错字率 0.01", QIDIAN_DEFAULT_CONFIG["typo_rate"] == 0.01)
check("默认逐字上屏", QIDIAN_DEFAULT_CONFIG["ime_mode"] == "char")
check("默认防休眠开启", QIDIAN_DEFAULT_CONFIG["prevent_sleep"] is True)
check("模式清单含草稿/立即/定时", [k for k, _ in QIDIAN_MODE_SPEC] == ["draft", "publish", "schedule"])

print("== normalize_qidian_config 边界与容错 ==")
d0 = normalize_qidian_config(None)
check("None 返回默认拷贝", d0 == QIDIAN_DEFAULT_CONFIG and d0 is not QIDIAN_DEFAULT_CONFIG)

d1 = normalize_qidian_config({
    "driver": "invalid",
    "ime_mode": "invalid",
    "cdp_port": True,
    "wpm_min": True,
    "wpm_max": 9999,
    "typo_rate": False,
    "prevent_sleep": 0,
    "app_path": 123,
})
check("非法 driver 回退 auto", d1["driver"] == "auto")
check("非法 ime_mode 回退 char", d1["ime_mode"] == "char")
check("布尔 cdp_port 回退 9223", d1["cdp_port"] == 9223)
check("布尔 wpm_min 不当成 1，回退 60", d1["wpm_min"] == 60)
check("wpm_max 钳位到上界", d1["wpm_max"] == WPM_MAX_BOUND)
check("布尔 typo_rate 不当成 0.0，回退默认", d1["typo_rate"] == 0.01)
check("prevent_sleep 转 bool", d1["prevent_sleep"] is False)
check("app_path 转 str", d1["app_path"] == "123")

d2 = normalize_qidian_config({
    "wpm_min": 220,
    "wpm_max": 120,
    "typo_rate": 0.9,
    "cdp_port": 70000,
})
check("wpm_min > wpm_max 时自动修正为 wpm_min <= wpm_max",
      d2["wpm_min"] == 120 and d2["wpm_max"] == 220)
check("typo_rate 钳位到上界", d2["typo_rate"] == TYPO_RATE_MAX)
check("越界端口回退 9223", d2["cdp_port"] == 9223)

d3 = normalize_qidian_config({"wpm_min": 1, "wpm_max": 5, "typo_rate": -1})
check("wpm 钳位到下界", d3["wpm_min"] == WPM_MIN_BOUND and d3["wpm_max"] == WPM_MIN_BOUND)
check("typo_rate 钳位到下界", d3["typo_rate"] == TYPO_RATE_MIN)

print("== 词表完整性 ==")
REQUIRED_VOCAB_KEYS = (
    "platformFanqie", "platformQidian",
    "driverElectron", "driverWeb", "driverUnknown",
    "btnProbe", "btnPause", "btnResume", "btnStopSave",
    "btnResumeCheckpoint", "btnDiscardCheckpoint",
    "tipHumanTyping", "tipTypoRate", "tipPreventSleep",
    "sectionHelp",
)
for k in REQUIRED_VOCAB_KEYS:
    v = QIDIAN_VOCAB.get(k)
    check(f"QIDIAN_VOCAB[{k}] 非空", bool(v))

if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("全部通过")
