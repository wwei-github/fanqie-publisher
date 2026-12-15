# -*- coding: utf-8 -*-
"""起点选择器配置、接口判定与驱动基类契约测试（零依赖）。"""
import inspect
import json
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


from platforms.qidian.selectors import (  # noqa: E402
    ELECTRON_SELECTORS,
    WEB_SELECTORS,
    QidianSelectors,
    interpret_qidian_api_response,
    load_selectors,
)
from platforms.qidian.driver_base import (  # noqa: E402
    PlaywrightQidianDriverBase,
    QidianAuthRequiredError,
    QidianBook,
    QidianCaptchaBlockedError,
    QidianChapterEntry,
    QidianDriver,
    QidianDriverError,
    QidianPublishRejectedError,
    QidianSubmitEvidence,
)

print("== interpret_qidian_api_response 分支验证 ==")
check("HTTP 500 -> fail", interpret_qidian_api_response(500, {"code": 0}) == ("fail", "HTTP 500"))
check("HTTP 200 code=0 -> ok", interpret_qidian_api_response(200, {"code": 0}) == ("ok", ""))
check("HTTP 200 code='0' -> ok", interpret_qidian_api_response(200, {"code": "0"}) == ("ok", ""))
check("HTTP 200 returnCode=0 -> ok", interpret_qidian_api_response(200, {"returnCode": 0}) == ("ok", ""))
check("HTTP 200 非0带中文 msg -> fail",
      interpret_qidian_api_response(200, {"code": 1004, "msg": "章节内容含敏感词"}) == ("fail", "章节内容含敏感词"))
check("HTTP 200 非0带 returnMsg -> fail",
      interpret_qidian_api_response(200, {"returnCode": -1, "returnMsg": "请先登录"}) == ("fail", "请先登录"))
check("HTTP 200 非0无消息 -> 默认错误码提示",
      interpret_qidian_api_response(200, {"ret": 403}) == ("fail", "接口返回错误码 403"))
check("布尔值 status=True 不误判为整数码",
      interpret_qidian_api_response(200, {"status": True}) == ("unknown", ""))
check("payload 为 None -> unknown",
      interpret_qidian_api_response(200, None) == ("unknown", ""))

print("== load_selectors 默认与 JSON 覆盖 ==")
s_web = load_selectors("web")
s_ele = load_selectors("electron")
check("WEB_SELECTORS 首页为 write.qq.com", s_web.home_url.startswith("https://write.qq.com"))
check("ELECTRON_SELECTORS 与 WEB_SELECTORS 类型一致",
      isinstance(s_web, QidianSelectors) and isinstance(s_ele, QidianSelectors))
check("WEB 与 ELECTRON 默认配置可用", s_web == WEB_SELECTORS and s_ele == ELECTRON_SELECTORS)

with tempfile.TemporaryDirectory() as tmp:
    ov = Path(tmp) / "sel.json"
    ov.write_text(json.dumps({"title_inputs": ["input.custom-title"]}), encoding="utf-8")
    s_ov = load_selectors("web", override_path=ov)
    check("JSON 覆盖单个字段生效", s_ov.title_inputs == ("input.custom-title",))
    check("未覆盖字段保留默认", s_ov.home_url == WEB_SELECTORS.home_url)

    ov.write_text("{bad json", encoding="utf-8")
    s_bad = load_selectors("web", override_path=ov)
    check("损坏 JSON 回退默认", s_bad == WEB_SELECTORS)

print("== 驱动基类与数据模型检查 ==")
check("QidianDriver 是抽象基类", inspect.isabstract(QidianDriver))
check("PlaywrightQidianDriverBase 继承 QidianDriver",
      issubclass(PlaywrightQidianDriverBase, QidianDriver))
check("异常继承链正确",
      issubclass(QidianAuthRequiredError, QidianDriverError)
      and issubclass(QidianCaptchaBlockedError, QidianDriverError)
      and issubclass(QidianPublishRejectedError, QidianDriverError))
ev = QidianSubmitEvidence(ok=True, api_confirmed=True, state_confirmed=False, chapter_id="c1")
bk = QidianBook(book_id="b1", name="测试作品", volumes=["正文卷"])
ch = QidianChapterEntry(chapter_id="c1", title="第一章", volume="正文卷", status="已发布")
check("数据类实例字段完整", ev.api_confirmed and bk.volumes == ["正文卷"] and ch.status == "已发布")

if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("全部通过")
