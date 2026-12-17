# -*- coding: utf-8 -*-
"""拟人打字机引擎（HumanTyper）：四层时间模型 + CDP 中文 IME + A/B/C 错字回删。"""

import asyncio
from dataclasses import dataclass, field
import math
import random

try:
    from pypinyin import lazy_pinyin as _pypinyin_lazy
except ImportError:
    _pypinyin_lazy = None


_COMMON_PINYIN = {
    "的": "de", "一": "yi", "是": "shi", "了": "le", "我": "wo", "不": "bu", "人": "ren",
    "在": "zai", "他": "ta", "有": "you", "这": "zhe", "个": "ge", "上": "shang", "们": "men",
    "来": "lai", "到": "dao", "时": "shi", "大": "da", "地": "di", "为": "wei", "子": "zi",
    "中": "zhong", "你": "ni", "说": "shuo", "生": "sheng", "国": "guo", "年": "nian", "着": "zhe",
    "就": "jiu", "那": "na", "和": "he", "要": "yao", "她": "ta", "出": "chu", "也": "ye",
    "得": "de", "里": "li", "后": "hou", "自": "zi", "以": "yi", "会": "hui", "家": "jia",
    "可": "ke", "下": "xia", "而": "er", "过": "guo", "天": "tian", "去": "qu", "能": "neng",
    "对": "dui", "小": "xiao", "多": "duo", "然": "ran", "于": "yu", "心": "xin", "学": "xue",
    "么": "me", "之": "zhi", "都": "dou", "好": "hao", "看": "kan", "起": "qi", "发": "fa",
    "当": "dang", "没": "mei", "成": "cheng", "只": "zhi", "如": "ru", "事": "shi", "把": "ba",
    "还": "hai", "用": "yong", "第": "di", "样": "yang", "道": "dao", "想": "xiang", "作": "zuo",
    "种": "zhong", "开": "kai", "美": "mei", "总": "zong", "从": "cong", "无": "wu", "情": "qing",
    "己": "ji", "面": "mian", "最": "zui", "女": "nv", "但": "dan", "现": "xian", "前": "qian",
    "些": "xie", "所": "suo", "同": "tong", "日": "ri", "手": "shou", "又": "you", "行": "xing",
    "意": "yi", "动": "dong", "方": "fang", "期": "qi", "它": "ta", "头": "tou", "经": "jing",
    "长": "chang", "儿": "er", "回": "hui", "位": "wei", "分": "fen", "爱": "ai", "老": "lao",
    "因": "yin", "很": "hen", "给": "gei", "名": "ming", "法": "fa", "间": "jian", "斯": "si",
    "知": "zhi", "世": "shi", "什": "shen", "两": "liang", "次": "ci", "使": "shi", "身": "shen",
    "者": "zhe", "被": "bei", "高": "gao", "已": "yi", "亲": "qin", "其": "qi", "进": "jin",
    "此": "ci", "话": "hua", "常": "chang", "与": "yu", "活": "huo", "正": "zheng", "感": "gan",
    "见": "jian", "明": "ming", "问": "wen", "力": "li", "理": "li", "尔": "er", "点": "dian",
    "文": "wen", "几": "ji", "定": "ding", "本": "ben", "公": "gong", "特": "te", "做": "zuo",
    "外": "wai", "孩": "hai", "相": "xiang", "西": "xi", "果": "guo", "走": "zou", "将": "jiang",
    "月": "yue", "十": "shi", "实": "shi", "向": "xiang", "声": "sheng", "车": "che", "全": "quan",
    "信": "xin", "重": "zhong", "三": "san", "机": "ji", "工": "gong", "物": "wu", "气": "qi",
    "每": "mei", "并": "bing", "别": "bie", "真": "zhen", "打": "da", "太": "tai", "新": "xin",
    "比": "bi", "才": "cai", "便": "bian", "夫": "fu", "再": "zai", "书": "shu", "部": "bu",
    "水": "shui", "像": "xiang", "眼": "yan", "等": "deng", "体": "ti", "却": "que", "加": "jia",
    "电": "dian", "主": "zhu", "界": "jie", "门": "men", "利": "li", "海": "hai", "受": "shou",
    "听": "ting", "表": "biao", "德": "de", "少": "shao", "克": "ke", "代": "dai", "员": "yuan",
    "许": "xu", "稜": "leng", "先": "xian", "口": "kou", "由": "you", "死": "si", "安": "an",
    "写": "xie", "性": "xing", "马": "ma", "光": "guang", "白": "bai", "或": "huo", "住": "zhu",
    "难": "nan", "望": "wang", "教": "jiao", "命": "ming", "花": "hua", "结": "jie", "乐": "le",
    "色": "se", "更": "geng", "拉": "la", "东": "dong", "神": "shen", "记": "ji", "处": "chu",
    "让": "rang", "母": "mu", "父": "fu", "应": "ying", "直": "zhi", "字": "zi", "场": "chang",
    "平": "ping", "报": "bao", "友": "you", "关": "guan", "放": "fang", "至": "zhi", "张": "zhang",
    "认": "ren", "接": "jie", "告": "gao", "入": "ru", "笑": "xiao", "内": "nei", "英": "ying",
    "军": "jun", "候": "hou", "民": "min", "岁": "sui", "往": "wang", "何": "he", "度": "du",
    "山": "shan", "觉": "jue", "路": "lu", "带": "dai", "万": "wan", "边": "bian", "风": "feng",
    "夜": "ye", "深": "shen", "沉": "chen", "灯": "deng", "停": "ting", "步": "bu", "远": "yuan",
    "楼": "lou", "轻": "qing", "叹": "tan", "急": "ji", "间": "jian", "意": "yi", "义": "yi",
    "局": "ju", "桌": "zhuo", "旧": "jiu", "慢": "man", "卡": "ka", "林": "lin", "翻": "fan",
    "笔": "bi", "空": "kong", "页": "ye", "号": "hao", "目": "mu", "窗": "chuang", "雨": "yu",
    "幕": "mu", "退": "tui", "推": "tui", "木": "mu", "响": "xiang", "散": "san", "刻": "ke",
    "突": "tu", "湿": "shi", "始": "shi", "终": "zhong", "口": "kou",
}

_FALLBACK_INITIALS = (
    "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h",
    "j", "q", "x", "zh", "ch", "sh", "r", "z", "c", "s", "y", "w",
)
_FALLBACK_FINALS = (
    "a", "o", "e", "i", "u", "ai", "ei", "ao", "ou",
    "an", "en", "ang", "eng", "ong", "ia", "ie", "iu", "uo",
)

CONFUSABLE_CHARS = {
    "的": ("得", "地"),
    "得": ("的", "地"),
    "地": ("的", "得"),
    "在": ("再",),
    "再": ("在",),
    "他": ("她", "它"),
    "她": ("他", "它"),
    "它": ("他", "她"),
    "做": ("作",),
    "作": ("做",),
    "像": ("象",),
    "象": ("像",),
    "那": ("哪",),
    "哪": ("那",),
    "已": ("以",),
    "以": ("已",),
    "和": ("合",),
    "时": ("十", "实"),
    "事": ("是", "世"),
    "是": ("事", "似"),
    "道": ("到",),
    "到": ("道",),
    "进": ("近",),
    "近": ("进",),
    "清": ("青", "轻"),
    "轻": ("清",),
    "声": ("生",),
    "生": ("声",),
    "夜": ("页", "也"),
    "旧": ("就",),
    "就": ("旧",),
    "慢": ("漫",),
    "推": ("退",),
    "退": ("推",),
}

_PINYIN_HOMOPHONES: dict[str, tuple[str, ...]] = {}
for _ch, _py in _COMMON_PINYIN.items():
    _PINYIN_HOMOPHONES.setdefault(_py, ())
    _PINYIN_HOMOPHONES[_py] = _PINYIN_HOMOPHONES[_py] + (_ch,)


def _get_confusables(ch: str) -> tuple[str, ...]:
    """返回该汉字的常见易混字或同音候选字，用于模拟选词错误。"""
    if ch in CONFUSABLE_CHARS:
        return CONFUSABLE_CHARS[ch]
    py = _COMMON_PINYIN.get(ch)
    if not py:
        return ()
    return tuple(c for c in _PINYIN_HOMOPHONES.get(py, ()) if c != ch)

QWERTY_NEIGHBORS = {
    "a": "qwsz", "b": "vghn", "c": "xdfv", "d": "serfcx", "e": "wsdr",
    "f": "drtgvc", "g": "ftyhbv", "h": "gyujnb", "i": "ujko", "j": "huikmn",
    "k": "jiolm", "l": "kop", "m": "njk", "n": "bhjm", "o": "iklp",
    "p": "ol", "q": "wa", "r": "edft", "s": "awedxz", "t": "rfgy",
    "u": "yhji", "v": "cfgb", "w": "qase", "x": "zsdc", "y": "tghu", "z": "asx",
}

_INTRA_PUNCT = set("，、；：,;:")
_END_PUNCT = set("。？！…?!.")
_ASCII_SHIFT_CHARS = set("~!@#$%^&*()_+{}|:\"<>?")


def is_cjk(ch: str) -> bool:
    """判断单个字符是否为常用中文汉字。"""
    if not ch or len(ch) != 1:
        return False
    code = ord(ch)
    return 0x4E00 <= code <= 0x9FFF


def char_to_pinyin(ch: str) -> list[str]:
    """返回单个汉字的小写 ASCII 拼音字母列表。"""
    if _pypinyin_lazy is not None:
        res = _pypinyin_lazy(ch)
        if res and res[0]:
            letters = [c for c in res[0].lower() if "a" <= c <= "z"]
            if letters:
                return letters
    py = _COMMON_PINYIN.get(ch)
    if py:
        return list(py)
    code = ord(ch)
    ini = _FALLBACK_INITIALS[code % len(_FALLBACK_INITIALS)]
    fin = _FALLBACK_FINALS[(code // len(_FALLBACK_INITIALS)) % len(_FALLBACK_FINALS)]
    return list(ini + fin)


@dataclass
class TypingConfig:
    wpm_min: int = 60
    wpm_max: int = 150
    typo_rate: float = 0.01
    ime_mode: str = "char"
    enable_long_pauses: bool = True
    long_pause_interval_min: int = 250
    long_pause_interval_max: int = 500
    long_pause_min_s: float = 5.0
    long_pause_max_s: float = 18.0
    seed: int | None = None
    time_scale: float = 1.0


@dataclass
class TypingProgress:
    typed_chars: int
    total_chars: int
    live_wpm: float
    eta_seconds: float
    simulated_seconds: float


@dataclass
class TypingResult:
    status: str
    typed_chars: int
    total_chars: int
    typos_injected: int
    typo_types: dict = field(default_factory=dict)
    simulated_seconds: float = 0.0
    effective_wpm: float = 0.0
    char_delays_s: list = field(default_factory=list)


class CadenceModel:
    """四层时间调制模型：基线漂移 + 对数正态抖动 + 语境停顿 + 长思考停顿。"""

    def __init__(self, cfg: TypingConfig, rng: random.Random):
        self.cfg = cfg
        self.rng = rng
        self.wpm_min = max(10.0, float(cfg.wpm_min))
        self.wpm_max = max(self.wpm_min, float(cfg.wpm_max))
        self.mid_wpm = 0.5 * (self.wpm_min + self.wpm_max)
        self.cur_wpm = rng.uniform(self.wpm_min, self.wpm_max)
        self._next_drift_at = rng.randint(80, 150)
        self._next_long_pause_at = rng.randint(
            cfg.long_pause_interval_min,
            max(cfg.long_pause_interval_min, cfg.long_pause_interval_max),
        )
        self._chars_seen = 0
        self._prev_is_ascii_word = False

    def next_char_timing(self, ch: str, *, is_title: bool) -> dict:
        """计算单个字符的各阶段耗时（秒）。"""
        self._chars_seen += 1
        if self._chars_seen >= self._next_drift_at:
            # 均值回归 AR(1) 随机游走，使阶段速度自然起伏但不跑飞
            step = self.rng.gauss(0.0, 0.16 * (self.wpm_max - self.wpm_min + 10.0))
            pulled = 0.72 * self.cur_wpm + 0.28 * self.mid_wpm + step
            self.cur_wpm = max(self.wpm_min, min(self.wpm_max, pulled))
            self._next_drift_at = self._chars_seen + self.rng.randint(80, 150)

        target_total_per_char = 60.0 / self.cur_wpm
        overhead_budget = 0.14 if is_title else (0.19 if self.cfg.enable_long_pauses else 0.14)
        base_core = max(0.11, target_total_per_char - overhead_budget)

        # 对数正态分布：E[exp(N(-0.5*s^2, s^2))] = 1.0，呈自然右偏
        sigma = 0.28
        factor = math.exp(self.rng.gauss(-0.5 * sigma * sigma, sigma))
        core_s = max(0.08, min(base_core * 2.6, base_core * factor))

        is_ascii_word = ch.isascii() and ch.isalnum()
        switch_s = 0.0
        if self._chars_seen > 1 and is_ascii_word != self._prev_is_ascii_word and ch != "\n":
            switch_s = self.rng.uniform(0.08, 0.18)
        self._prev_is_ascii_word = is_ascii_word

        pause_s = 0.0
        if ch == "\n":
            pause_s = self.rng.uniform(1.5, 4.5)
        elif ch in _END_PUNCT:
            pause_s = self.rng.uniform(0.7, 2.2)
        elif ch in _INTRA_PUNCT:
            pause_s = self.rng.uniform(0.3, 0.9)

        long_pause_s = 0.0
        if not is_title and self.cfg.enable_long_pauses and self._chars_seen >= self._next_long_pause_at:
            long_pause_s = self.rng.uniform(self.cfg.long_pause_min_s, self.cfg.long_pause_max_s)
            self._next_long_pause_at = self._chars_seen + self.rng.randint(
                self.cfg.long_pause_interval_min,
                max(self.cfg.long_pause_interval_min, self.cfg.long_pause_interval_max),
            )

        return {
            "core_s": core_s,
            "switch_s": switch_s,
            "pause_s": pause_s,
            "long_pause_s": long_pause_s,
        }


_PARA_CHECK_INTERVAL = 20


class HumanTyper:
    """基于 CDP Input.* 事件的拟人逐字输入器。"""

    def __init__(self, cdp, config: TypingConfig | None = None):
        self.cdp = cdp
        self.config = config or TypingConfig()
        self.rng = random.Random(self.config.seed)

    async def _sleep(self, seconds: float, is_paused, is_cancelled) -> tuple[float, bool]:
        """可中断且支持暂停的等待。返回 (实际计入的模拟耗时, 是否被取消)。"""
        if seconds <= 0:
            return 0.0, bool(is_cancelled and is_cancelled())

        while is_paused and is_paused():
            if is_cancelled and is_cancelled():
                return 0.0, True
            if self.config.time_scale > 0:
                await asyncio.sleep(0.08)
            else:
                break

        if is_cancelled and is_cancelled():
            return 0.0, True

        scale = max(0.0, float(self.config.time_scale))
        if scale == 0.0:
            return seconds, False

        real_total = seconds * scale
        elapsed = 0.0
        while elapsed < real_total:
            if is_cancelled and is_cancelled():
                return elapsed / scale, True
            while is_paused and is_paused():
                if is_cancelled and is_cancelled():
                    return elapsed / scale, True
                await asyncio.sleep(0.08)
            chunk = min(0.15, real_total - elapsed)
            await asyncio.sleep(chunk)
            elapsed += chunk
        return seconds, False

    async def _send_key(self, key: str, code: str = "", vk: int = 0, text: str = ""):
        down = {"type": "keyDown" if text else "rawKeyDown", "key": key}
        if code:
            down["code"] = code
        if vk:
            down["windowsVirtualKeyCode"] = vk
            down["nativeVirtualKeyCode"] = vk
        if text:
            down["text"] = text
            down["unmodifiedText"] = text
        await self.cdp.send("Input.dispatchKeyEvent", down)

        up = {"type": "keyUp", "key": key}
        if code:
            up["code"] = code
        if vk:
            up["windowsVirtualKeyCode"] = vk
            up["nativeVirtualKeyCode"] = vk
        await self.cdp.send("Input.dispatchKeyEvent", up)

    async def _send_backspace(self):
        await self._send_key("Backspace", code="Backspace", vk=8)

    async def _send_enter(self):
        await self._send_key("Enter", code="Enter", vk=13, text="\r")

    async def _send_ime_composition(self, comp_text: str):
        n = len(comp_text)
        await self.cdp.send(
            "Input.imeSetComposition",
            {
                "text": comp_text,
                "selectionStart": n,
                "selectionEnd": n,
            },
        )

    async def _type_cjk_char(
        self,
        ch: str,
        core_s: float,
        *,
        typo_a: bool,
        is_paused,
        is_cancelled,
    ) -> tuple[float, bool]:
        """用 IME 组合 + insertText 上屏单个汉字（ime_mode='direct' 时跳过组词直接逐字上屏）。"""
        if self.config.ime_mode == "direct":
            dt, cancelled = await self._sleep(core_s, is_paused, is_cancelled)
            await self.cdp.send("Input.insertText", {"text": ch})
            return dt, cancelled

        letters = char_to_pinyin(ch)
        sim = 0.0
        key_count = len(letters) + (2 if typo_a else 0)
        per_step = core_s * 0.72 / max(1, key_count)
        select_pause = core_s * 0.28

        if typo_a and len(letters) >= 1:
            # 在某一步敲错一个键盘邻键，再退格改回
            err_pos = self.rng.randint(0, len(letters) - 1)
            prefix = ""
            for i, lt in enumerate(letters):
                if i == err_pos:
                    neighbors = QWERTY_NEIGHBORS.get(lt, "aoe")
                    wrong_lt = self.rng.choice(neighbors)
                    await self._send_ime_composition(prefix + wrong_lt)
                    dt, cancelled = await self._sleep(
                        self.rng.uniform(0.15, 0.30), is_paused, is_cancelled
                    )
                    sim += dt
                    if cancelled:
                        await self.cdp.send("Input.insertText", {"text": ch})
                        return sim, True
                    await self._send_ime_composition(prefix)
                    dt, cancelled = await self._sleep(per_step, is_paused, is_cancelled)
                    sim += dt
                    if cancelled:
                        await self.cdp.send("Input.insertText", {"text": ch})
                        return sim, True
                prefix += lt
                await self._send_ime_composition(prefix)
                dt, cancelled = await self._sleep(per_step, is_paused, is_cancelled)
                sim += dt
                if cancelled:
                    await self.cdp.send("Input.insertText", {"text": ch})
                    return sim, True
        else:
            prefix = ""
            for lt in letters:
                prefix += lt
                await self._send_ime_composition(prefix)
                dt, cancelled = await self._sleep(per_step, is_paused, is_cancelled)
                sim += dt
                if cancelled:
                    await self.cdp.send("Input.insertText", {"text": ch})
                    return sim, True

        dt, cancelled = await self._sleep(select_pause, is_paused, is_cancelled)
        sim += dt
        await self.cdp.send("Input.insertText", {"text": ch})
        return sim, cancelled

    async def _type_plain_char(self, ch: str, core_s: float, is_paused, is_cancelled) -> tuple[float, bool]:
        if ch == "\n":
            await self._send_enter()
        elif ch.isascii():
            code = ""
            vk = 0
            if "a" <= ch.lower() <= "z":
                code = f"Key{ch.upper()}"
                vk = ord(ch.upper())
            elif "0" <= ch <= "9":
                code = f"Digit{ch}"
                vk = ord(ch)
            elif ch == " ":
                code = "Space"
                vk = 32
            await self._send_key(ch, code=code, vk=vk, text=ch)
        else:
            await self.cdp.send("Input.insertText", {"text": ch})
        dt, cancelled = await self._sleep(core_s, is_paused, is_cancelled)
        return dt, cancelled

    def _is_safe_cjk_pos(self, text: str, idx: int) -> bool:
        """跳过每段首尾 2 字及非汉字，只在正文安全区注入偶发错字。"""
        ch = text[idx]
        if not is_cjk(ch):
            return False
        left_nl = text.rfind("\n", 0, idx)
        right_nl = text.find("\n", idx + 1)
        para_start = left_nl + 1
        para_end = len(text) if right_nl < 0 else right_nl
        return (idx - para_start) >= 2 and (para_end - 1 - idx) >= 2

    def _pick_typo_kind(self, text: str, idx: int) -> str | None:
        ch = text[idx]
        has_confusable = bool(_get_confusables(ch))
        can_c = (
            has_confusable
            and idx + 1 < len(text)
            and self._is_safe_cjk_pos(text, idx + 1)
        )
        r = self.rng.random()
        if r < 0.60:
            return "A"
        if r < 0.90 and has_confusable:
            return "B"
        if can_c:
            return "C"
        if has_confusable:
            return "B"
        return "A"

    async def type_text(
        self,
        text: str,
        *,
        start_offset: int = 0,
        is_title: bool = False,
        is_paused=None,
        is_cancelled=None,
        on_progress=None,
        on_paragraph_done=None,
    ) -> TypingResult:
        """逐字拟人敲入文本，返回统计与最终状态。"""
        total = len(text)
        idx = max(0, min(start_offset, total))
        cadence = CadenceModel(self.config, self.rng)
        typo_rate = 0.0 if is_title else max(0.0, float(self.config.typo_rate))

        sim_total = 0.0
        typos = 0
        typo_types = {"A": 0, "B": 0, "C": 0}
        char_delays: list[float] = []
        since_para_report = 0
        session_typed = 0

        def _make_progress(cur_idx: int) -> TypingProgress:
            mins = sim_total / 60.0
            live_wpm = (session_typed / mins) if mins > 1e-6 else float(cadence.cur_wpm)
            rem_chars = max(0, total - cur_idx)
            eta = (rem_chars / live_wpm * 60.0) if live_wpm > 1.0 else 0.0
            return TypingProgress(
                typed_chars=cur_idx,
                total_chars=total,
                live_wpm=live_wpm,
                eta_seconds=eta,
                simulated_seconds=sim_total,
            )

        while idx < total:
            if is_cancelled and is_cancelled():
                break

            ch = text[idx]
            timing = cadence.next_char_timing(ch, is_title=is_title)
            step_sim = 0.0

            if timing["switch_s"] > 0:
                dt, cancelled = await self._sleep(timing["switch_s"], is_paused, is_cancelled)
                step_sim += dt
                if cancelled:
                    sim_total += step_sim
                    break

            inject_kind = None
            if typo_rate > 0 and self._is_safe_cjk_pos(text, idx) and self.rng.random() < typo_rate:
                inject_kind = self._pick_typo_kind(text, idx)

            if inject_kind == "C":
                wrong_ch = self.rng.choice(_get_confusables(ch))
                next_ch = text[idx + 1]
                timing2 = cadence.next_char_timing(next_ch, is_title=is_title)

                dt, _ = await self._type_cjk_char(
                    wrong_ch, timing["core_s"], typo_a=False, is_paused=is_paused, is_cancelled=is_cancelled
                )
                step_sim += dt
                dt2, _ = await self._type_cjk_char(
                    next_ch, timing2["core_s"], typo_a=False, is_paused=is_paused, is_cancelled=is_cancelled
                )
                step_sim += dt2

                # 察觉到前前一字打错，停顿并连删 2 字再依次重敲
                dt_notice, _ = await self._sleep(self.rng.uniform(0.30, 0.70), is_paused, is_cancelled)
                step_sim += dt_notice
                await self._send_backspace()
                dt_bs1, _ = await self._sleep(self.rng.uniform(0.08, 0.14), is_paused, is_cancelled)
                await self._send_backspace()
                dt_bs2, _ = await self._sleep(self.rng.uniform(0.10, 0.18), is_paused, is_cancelled)
                step_sim += dt_bs1 + dt_bs2

                dt_fix1, _ = await self._type_cjk_char(
                    ch, timing["core_s"] * 0.9, typo_a=False, is_paused=is_paused, is_cancelled=is_cancelled
                )
                dt_fix2, cancelled = await self._type_cjk_char(
                    next_ch, timing2["core_s"] * 0.9, typo_a=False, is_paused=is_paused, is_cancelled=is_cancelled
                )
                step_sim += dt_fix1 + dt_fix2
                typos += 1
                typo_types["C"] += 1

                # 附带第二字的停顿
                extra_after = timing2["pause_s"] + timing2["long_pause_s"]
                if extra_after > 0 and not cancelled:
                    dt_ex, cancelled = await self._sleep(extra_after, is_paused, is_cancelled)
                    step_sim += dt_ex

                sim_total += step_sim
                char_delays.append(step_sim * 0.5)
                char_delays.append(step_sim * 0.5)
                idx += 2
                session_typed += 2
                since_para_report += 2

                prog = _make_progress(idx)
                if on_progress:
                    on_progress(prog)
                if since_para_report >= _PARA_CHECK_INTERVAL or idx >= total:
                    since_para_report = 0
                    if on_paragraph_done:
                        await on_paragraph_done(idx, text[:idx], prog)
                if cancelled:
                    break
                continue

            if inject_kind == "B":
                wrong_ch = self.rng.choice(_get_confusables(ch))
                dt_w, _ = await self._type_cjk_char(
                    wrong_ch, timing["core_s"], typo_a=False, is_paused=is_paused, is_cancelled=is_cancelled
                )
                step_sim += dt_w
                dt_notice, _ = await self._sleep(self.rng.uniform(0.25, 0.60), is_paused, is_cancelled)
                step_sim += dt_notice
                await self._send_backspace()
                dt_bs, _ = await self._sleep(self.rng.uniform(0.09, 0.16), is_paused, is_cancelled)
                step_sim += dt_bs
                dt_fix, cancelled = await self._type_cjk_char(
                    ch, timing["core_s"] * 0.9, typo_a=False, is_paused=is_paused, is_cancelled=is_cancelled
                )
                step_sim += dt_fix
                typos += 1
                typo_types["B"] += 1
            elif is_cjk(ch):
                is_a = inject_kind == "A"
                dt_c, cancelled = await self._type_cjk_char(
                    ch, timing["core_s"], typo_a=is_a, is_paused=is_paused, is_cancelled=is_cancelled
                )
                step_sim += dt_c
                if is_a:
                    typos += 1
                    typo_types["A"] += 1
            else:
                dt_p, cancelled = await self._type_plain_char(
                    ch, timing["core_s"], is_paused, is_cancelled
                )
                step_sim += dt_p

            if not cancelled:
                after_s = timing["pause_s"] + timing["long_pause_s"]
                if after_s > 0:
                    dt_after, cancelled = await self._sleep(after_s, is_paused, is_cancelled)
                    step_sim += dt_after

            sim_total += step_sim
            char_delays.append(step_sim)
            idx += 1
            session_typed += 1
            since_para_report += 1

            prog = _make_progress(idx)
            if on_progress:
                on_progress(prog)

            if ch == "\n" or since_para_report >= _PARA_CHECK_INTERVAL or idx >= total:
                since_para_report = 0
                if on_paragraph_done:
                    await on_paragraph_done(idx, text[:idx], prog)

            if cancelled:
                break

        status = "completed" if idx >= total else "stopped"
        mins = sim_total / 60.0
        effective_wpm = (session_typed / mins) if mins > 1e-6 else 0.0
        return TypingResult(
            status=status,
            typed_chars=idx,
            total_chars=total,
            typos_injected=typos,
            typo_types=typo_types,
            simulated_seconds=sim_total,
            effective_wpm=effective_wpm,
            char_delays_s=char_delays,
        )
