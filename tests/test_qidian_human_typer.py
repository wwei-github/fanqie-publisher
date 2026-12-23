# -*- coding: utf-8 -*-
"""拟人打字机引擎与 CDP IME 错字回删模拟测试（零依赖）。"""
import asyncio
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FAILED = []


def check(label, cond, detail=""):
    print(("  [PASS] " if cond else "  [FAIL] ") + label + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        FAILED.append(label)


from platforms.qidian.human_typer import (  # noqa: E402
    HumanTyper,
    TypingConfig,
    char_to_pinyin,
    is_cjk,
)


class FakeCDPEditor:
    """模拟 Chromium 编辑器在 CDP Input.* 指令下的真实状态迁移。"""

    def __init__(self):
        self.buffer = ""
        self.composition = ""
        self.events = []
        self.ime_composition_count = 0
        self.insert_text_count = 0
        self.enter_events = []
        self.key_event_count = 0
        self.paste_count = 0

    async def send(self, method: str, params: dict | None = None):
        params = params or {}
        self.events.append((method, params))
        if "paste" in method.lower():
            self.paste_count += 1
            raise AssertionError("严禁使用 paste 事件")
        if method == "Input.imeSetComposition":
            self.ime_composition_count += 1
            self.composition = params.get("text", "")
        elif method == "Input.insertText":
            self.insert_text_count += 1
            self.composition = ""
            self.buffer += params.get("text", "")
        elif method == "Input.dispatchKeyEvent":
            self.key_event_count += 1
            etype = params.get("type", "")
            key = params.get("key", "")
            if etype in ("rawKeyDown", "keyDown"):
                if key == "Enter":
                    self.enter_events.append(dict(params))
                    self.composition = ""
                    self.buffer += "\n"
                elif key == "Backspace":
                    if self.composition:
                        self.composition = self.composition[:-1]
                    elif self.buffer:
                        self.buffer = self.buffer[:-1]
                else:
                    txt = params.get("text")
                    if txt:
                        self.buffer += txt
        return {}


SAMPLE_400 = (
    "夜色深沉，巷口路灯忽明忽暗，他在风里停下脚步，看着远处那座灯火未熄的老楼。\n"
    "她轻轻叹了口气，说这件事本来就不该做得这么急，可是时间已经不等人了。"
    "如果再拖下去，他们之前准备的一切都会失去意义，连带着这里的布局也会被彻底打乱。\n"
    "桌上的旧表走得极慢，秒针在凌晨两点零五分的位置卡了一下，然后继续往前走。"
    "林远翻开笔记本，在空白页写下代号 A7 和日期 2026，目光却还停在窗外的雨幕里。\n"
    "他知道自己没有退路了，于是深吸一口气，推开沉重的木门走了出去。"
    "风声与雨声混在一起，像是某种遥远的回响，在空旷的街道上久久不散。"
    "那一刻，他突然想起十年前那个同样潮湿的夜晚，以及那句始终没有说出口的话。"
)

SAMPLE_800 = (SAMPLE_400 + "\n") * 3


async def run_all():
    print("== 基础汉字与拼音工具 ==")
    check("is_cjk 识别汉字与非汉字", is_cjk("他") and not is_cjk("A") and not is_cjk("，"))
    py_a = char_to_pinyin("他")
    check("char_to_pinyin 返回小写 ASCII 字母序列",
          len(py_a) >= 1 and all("a" <= c <= "z" for c in py_a))

    print("== 测试 1：400 字样本含 A/B/C 三类错字回删后 100% 还原 ==")
    ed1 = FakeCDPEditor()
    typer1 = HumanTyper(
        ed1,
        TypingConfig(wpm_min=60, wpm_max=150, typo_rate=0.08, seed=42, time_scale=0.0),
    )
    para_checks = []

    async def on_para(typed_chars, expected_prefix, progress):
        para_checks.append((typed_chars, ed1.buffer == expected_prefix))

    res1 = await typer1.type_text(SAMPLE_400, on_paragraph_done=on_para)
    check("文本 100% 精确还原", ed1.buffer == SAMPLE_400,
          f"len={len(ed1.buffer)} vs {len(SAMPLE_400)}")
    check("无未提交 composition 残留", ed1.composition == "")
    check("零 paste 事件", ed1.paste_count == 0)
    check("触发大量 IME 组合与 insertText",
          ed1.ime_composition_count > 100 and ed1.insert_text_count > 100)
    check("A/B/C 三类错字均触发并修正",
          res1.typo_types.get("A", 0) > 0
          and res1.typo_types.get("B", 0) > 0
          and res1.typo_types.get("C", 0) > 0,
          str(res1.typo_types))
    check("每个自然段回读与前缀完全一致",
          len(para_checks) >= 4 and all(ok for _, ok in para_checks))

    print("== 测试 2：800 字默认手速（60~150 字/分）分布与停顿 ==")
    ed2 = FakeCDPEditor()
    typer2 = HumanTyper(
        ed2,
        TypingConfig(wpm_min=60, wpm_max=150, typo_rate=0.01, seed=7, time_scale=0.0),
    )
    res2 = await typer2.type_text(SAMPLE_800)
    check("800 字全文精确还原", ed2.buffer == SAMPLE_800)
    check("有效字速落在真实人类手速区间附近 (55~165 WPM)",
          55.0 <= res2.effective_wpm <= 165.0,
          f"wpm={res2.effective_wpm:.2f}")
    delays = res2.char_delays_s
    normal_delays = [d for ch, d in zip(SAMPLE_800, delays) if is_cjk(ch)]
    punct_delays = [d for ch, d in zip(SAMPLE_800, delays) if ch in "，。？！；\n"]
    check("单字间隔存在显著自然波动 (stdev>0 且 max/min>2)",
          statistics.stdev(normal_delays) > 0.03
          and (max(normal_delays) / max(min(normal_delays), 1e-6)) > 2.0)
    check("标点与换行平均耗时高于普通汉字",
          statistics.mean(punct_delays) > statistics.mean(normal_delays) * 1.5,
          f"punct={statistics.mean(punct_delays):.2f} vs norm={statistics.mean(normal_delays):.2f}")
    check("触发长思考停顿 (单字总耗时 >= 5.0s)", any(d >= 5.0 for d in delays))

    print("== 测试 3：标题模式强制关闭错字注入 ==")
    ed3 = FakeCDPEditor()
    typer3 = HumanTyper(
        ed3,
        TypingConfig(wpm_min=80, wpm_max=150, typo_rate=0.20, seed=99, time_scale=0.0),
    )
    title_sample = "第十章 夜半敲门声与旧案真相"
    res3 = await typer3.type_text(title_sample, is_title=True)
    check("标题 typos_injected == 0", res3.typos_injected == 0)
    check("标题全文精确还原", ed3.buffer == title_sample)

    print("== 测试 4：断点 start_offset 续打 ==")
    ed4 = FakeCDPEditor()
    split_pos = 120
    ed4.buffer = SAMPLE_400[:split_pos]
    typer4 = HumanTyper(
        ed4,
        TypingConfig(wpm_min=60, wpm_max=150, typo_rate=0.02, seed=11, time_scale=0.0),
    )
    res4 = await typer4.type_text(SAMPLE_400, start_offset=split_pos)
    check("续打完成后全文精确拼接一致", ed4.buffer == SAMPLE_400)
    check("续打结果记录总字数", res4.typed_chars == len(SAMPLE_400))

    print("== 测试 5：暂停与取消立即响应 ==")
    ed5 = FakeCDPEditor()
    typer5 = HumanTyper(
        ed5,
        TypingConfig(wpm_min=60, wpm_max=150, typo_rate=0.01, seed=5, time_scale=0.0),
    )
    cancel_flag = {"stop": False}

    def on_prog(p):
        if p.typed_chars >= 50:
            cancel_flag["stop"] = True

    res5 = await typer5.type_text(
        SAMPLE_400,
        is_cancelled=lambda: cancel_flag["stop"],
        on_progress=on_prog,
    )
    check("取消后返回 status == stopped", res5.status == "stopped")
    check("停在中间且已敲内容精确匹配前缀",
          50 <= res5.typed_chars < len(SAMPLE_400)
          and ed5.buffer == SAMPLE_400[:res5.typed_chars])

    print("== 测试 6：Enter 发送 keyDown 且带 text='\\r' 兼容原生编辑器 ==")
    ed6 = FakeCDPEditor()
    typer6 = HumanTyper(
        ed6,
        TypingConfig(wpm_min=100, wpm_max=150, typo_rate=0.0, enable_long_pauses=False, time_scale=0.0),
    )
    await typer6.type_text("第一段\n第二段")
    check("Enter 事件记录 1 次且含 text='\\r'",
          len(ed6.enter_events) == 1
          and ed6.enter_events[0].get("type") == "keyDown"
          and ed6.enter_events[0].get("text") == "\r",
          ed6.enter_events)
    check("两段结果精准匹配", ed6.buffer == "第一段\n第二段")

    print("== 测试 7：ime_mode='direct' 逐字直插上屏，不发 imeSetComposition 避免纠偏二次拼漏 ==")
    ed7 = FakeCDPEditor()
    typer7 = HumanTyper(
        ed7,
        TypingConfig(wpm_min=90, wpm_max=130, typo_rate=0.0, ime_mode="direct", enable_long_pauses=False, time_scale=0.0),
    )
    direct_sample = "原本薄薄的晨雾不但没随着日头升高散去。"
    res7 = await typer7.type_text(direct_sample, is_title=True)
    check("direct 模式全文精确直插", ed7.buffer == direct_sample and res7.typed_chars == len(direct_sample))
    check("direct 模式零 imeSetComposition 事件", ed7.ime_composition_count == 0, ed7.ime_composition_count)
    check("direct 模式仍保留逐字耗时模拟", res7.simulated_seconds > 2.0, res7.simulated_seconds)


asyncio.run(run_all())

if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("全部通过")
