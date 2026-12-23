# -*- coding: utf-8 -*-
"""起点「作家助手」共用文案、默认配置与参数校验。

界面与命令行共用这一份中文文案，避免同一条说明在多个入口里各写一遍。
"""

QIDIAN_WEB_URL = "https://write.qq.com/"
QIDIAN_CHECKPOINT_FILE_NAME = ".qidian_checkpoint.json"
QIDIAN_AUTH_FILE_PREFIX = ".auth_qidian"

WPM_MIN_BOUND = 20
WPM_MAX_BOUND = 600
TYPO_RATE_MIN = 0.0
TYPO_RATE_MAX = 0.08
CDP_PORT_MIN = 1024
CDP_PORT_MAX = 65535

VALID_DRIVERS = ("auto", "electron", "web")
VALID_IME_MODES = ("char", "word_mix")

QIDIAN_DEFAULT_CONFIG = {
    "driver": "auto",
    "app_path": "",
    "cdp_port": 9223,
    "wpm_min": 60,
    "wpm_max": 150,
    "typo_rate": 0.01,
    "ime_mode": "char",
    "prevent_sleep": True,
    "headless": False,
}

QIDIAN_MODE_SPEC = (
    ("draft", ("存草稿", "pub")),
    ("publish", ("立即发布", "pub")),
    ("schedule", ("定时发布", "pub")),
)

QIDIAN_VOCAB = {
    "platformFanqie": "番茄作家",
    "platformQidian": "起点作家助手",
    "driverElectron": "● 桌面端后台接管",
    "driverWeb": "● 网页版云同步兜底",
    "driverUnknown": "○ 未探测客户端",
    "btnProbe": "检测客户端",
    "btnPause": "暂停",
    "btnResume": "继续",
    "btnStopSave": "停止并保存草稿",
    "btnResumeCheckpoint": "从断点续打",
    "btnDiscardCheckpoint": "清空重打",
    "tipHumanTyping": "按真人码字节奏逐字录入（默认 60～150 字/分，含停顿与随机波动），全程不走剪贴板。",
    "tipTypoRate": "仅在正文安全区偶发模拟拼写/同音错字并立即回删修正，发布前会全文回读确保零错字。",
    "tipPreventSleep": "长耗时打字期间阻止系统休眠断连（允许屏幕熄灭省电），任务结束自动释放。",
    "sectionHelp": {
        "客户端驱动": "优先后台接管本机「作家助手」桌面端；若客户端禁用调试端口，则自动改用同账号云同步的网页版 write.qq.com。",
        "拟人手速": "控制每分钟有效字数范围与错字回删频率。默认 60～150 字/分，约 20～40 分钟敲完一章。",
        "断点续打": "中断后再次启动会自动比对线上草稿正文，仅当确认为本地原稿前缀时才接着往后敲，防止重复拼接。",
    },
}


def _is_real_number(v) -> bool:
    """判断是否为真实 int/float（排除 Python 中继承自 int 的 bool）。"""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def normalize_qidian_config(raw: dict | None) -> dict:
    """合并并校验起点配置，非法类型或越界值一律回退或钳位到安全范围。"""
    cfg = dict(QIDIAN_DEFAULT_CONFIG)
    if not isinstance(raw, dict):
        return cfg

    drv = raw.get("driver", cfg["driver"])
    if isinstance(drv, str) and drv in VALID_DRIVERS:
        cfg["driver"] = drv

    ime = raw.get("ime_mode", cfg["ime_mode"])
    if isinstance(ime, str) and ime in VALID_IME_MODES:
        cfg["ime_mode"] = ime

    if "app_path" in raw and raw["app_path"] is not None:
        cfg["app_path"] = str(raw["app_path"]).strip()

    port = raw.get("cdp_port", cfg["cdp_port"])
    if _is_real_number(port):
        p_int = int(port)
        if CDP_PORT_MIN <= p_int <= CDP_PORT_MAX:
            cfg["cdp_port"] = p_int

    wmin = raw.get("wpm_min", cfg["wpm_min"])
    wmax = raw.get("wpm_max", cfg["wpm_max"])
    wmin_int = int(wmin) if _is_real_number(wmin) else cfg["wpm_min"]
    wmax_int = int(wmax) if _is_real_number(wmax) else cfg["wpm_max"]
    wmin_int = max(WPM_MIN_BOUND, min(WPM_MAX_BOUND, wmin_int))
    wmax_int = max(WPM_MIN_BOUND, min(WPM_MAX_BOUND, wmax_int))
    if wmin_int > wmax_int:
        wmin_int, wmax_int = wmax_int, wmin_int
    cfg["wpm_min"] = wmin_int
    cfg["wpm_max"] = wmax_int

    tr = raw.get("typo_rate", cfg["typo_rate"])
    if _is_real_number(tr):
        tr_f = float(tr)
        cfg["typo_rate"] = max(TYPO_RATE_MIN, min(TYPO_RATE_MAX, tr_f))

    if "prevent_sleep" in raw:
        cfg["prevent_sleep"] = bool(raw["prevent_sleep"])
    if "headless" in raw:
        cfg["headless"] = bool(raw["headless"])

    return cfg
