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
    clean_tinymce_body,
    extract_qidian_draft_id,
    join_editor_blocks,
    parse_qidian_book_items,
    parse_qidian_draft_items,
    parse_qidian_volume_chapters,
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
check("HTTP 200 returnCode=2000 -> ok",
      interpret_qidian_api_response(200, {"returnCode": 2000, "returnMsg": "成功"}) == ("ok", ""))
check("HTTP 200 returnCode=1000000 -> ok",
      interpret_qidian_api_response(200, {"returnCode": 1000000, "returnMsg": "已发布章节列表"}) == ("ok", ""))
check("HTTP 200 code='2000' -> ok",
      interpret_qidian_api_response(200, {"code": "2000"}) == ("ok", ""))
check("HTTP 200 code='1000000' -> ok",
      interpret_qidian_api_response(200, {"code": "1000000"}) == ("ok", ""))
check("HTTP 200 returnCode=4000 -> fail",
      interpret_qidian_api_response(200, {"returnCode": 4000, "returnMsg": "活动已过期"}) == ("fail", "活动已过期"))
check("布尔值 status=True 不误判为整数码",
      interpret_qidian_api_response(200, {"status": True}) == ("unknown", ""))
check("payload 为 None -> unknown",
      interpret_qidian_api_response(200, None) == ("unknown", ""))

print("== load_selectors 默认与 JSON 覆盖 ==")
s_web = load_selectors("web")
s_ele = load_selectors("electron")
check("WEB_SELECTORS 首页为 /portal/dashboard/books",
      s_web.home_url == "https://write.qq.com/portal/dashboard/books")
check("WEB_SELECTORS 作品列表页为 /portal/dashboard/books",
      s_web.book_list_url == "https://write.qq.com/portal/dashboard/books")
check("WEB_SELECTORS 新建章节页模板正确",
      s_web.new_chapter_url_tpl == "https://write.qq.com/portal/booknovels/chaptertmp/CBID/{book_id}/addType/1.html#ccid=new")
check("WEB_SELECTORS 包含侧栏新建章节与折叠按钮选择器",
      "a.ne-st-item[href='#ccid=new']" in s_web.new_chapter_link_selectors
      and ".side-coll-btn" in s_web.sidebar_toggle_selectors)
check("WEB_SELECTORS 卷章节接口模板正确",
      "/ccauthorweb/Chapter/getVolumeChapters/CBID/{book_id}" in s_web.volume_chapters_api_tpl)
check("WEB_SELECTORS 包含 li[data-cbid] / mce_0_ifr / #inputTitle",
      "li[data-cbid]" in s_web.book_card_selectors
      and "mce_0_ifr" in s_web.body_iframe_names
      and "#inputTitle" in s_web.title_inputs)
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

print("== 实测作品解析、分卷章节解析与 TinyMCE 文本清洗 ==")
books_parsed = parse_qidian_book_items([
    {
        "cbid": "37732287304988207",
        "data_item": '{"title":"仙路有主，我自开天","statusName":"连载中"}',
        "fallback_title": "",
    },
    {
        "cbid": "37732287304988207",
        "data_item": '{"title":"仙路有主，我自开天","statusName":"连载中"}',
        "fallback_title": "",
    },
    {
        "cbid": "37686967004968009",
        "data_item": "{bad json",
        "fallback_title": "替死人讨公道，我拿遗产成圣",
    },
])
check("parse_qidian_book_items 去重并支持 data_item 与兜底标题",
      len(books_parsed) == 2
      and books_parsed[0].book_id == "37732287304988207"
      and books_parsed[0].name == "仙路有主，我自开天"
      and books_parsed[0].status == "连载中"
      and books_parsed[1].name == "替死人讨公道，我拿遗产成圣")

vol_payload = {
    "returnCode": 1000000,
    "result": {
        "volumes": [
            {
                "volumename": "青河夜雨",
                "showtitle": "第一卷 青河夜雨",
                "chapters": [
                    {"chapterid": "1", "chaptertitle": "第一章 初见", "status": "1"},
                ],
            },
            {
                "volumename": "剑舟行",
                "showtitle": "第二卷 剑舟行",
                "chapters": [
                    {"chapterid": "2", "chaptertitle": "第二章 剑舟", "status": "1"},
                ],
            },
        ]
    },
}
vols_all, chs_all = parse_qidian_volume_chapters(vol_payload)
check("parse_qidian_volume_chapters 返回全部分卷与章节",
      vols_all == ["第一卷 青河夜雨", "第二卷 剑舟行"] and len(chs_all) == 2)
vols_f, chs_f = parse_qidian_volume_chapters(vol_payload, volume_name="青河夜雨")
check("parse_qidian_volume_chapters 支持不带前缀按卷过滤",
      len(chs_f) == 1 and chs_f[0].title == "第一章 初见")

check("clean_tinymce_body 空编辑器单换行清洗为空串", clean_tinymce_body("\n") == "" and clean_tinymce_body("\r\n") == "")
check("clean_tinymce_body 保留真实多行正文", clean_tinymce_body("第一段\n第二段\n") == "第一段\n第二段")

print("== join_editor_blocks TinyMCE 块级段落拼接（回归：段间不得双换行，刚按回车保留尾\\n） ==")
check("空编辑器 [''] / [] 返回空串", join_editor_blocks([""]) == "" and join_editor_blocks([]) == "")
ch36_p1 = "二月十二日巳时，青河县县衙后堂气压低得几乎让人喘不过气。"
check("单段正文原样 28 字", len(join_editor_blocks([ch36_p1])) == 28 and join_editor_blocks([ch36_p1]) == ch36_p1)
after_enter = join_editor_blocks([ch36_p1, ""])
check("刚按回车后两块精确 29 字且以单\\n结尾", after_enter == ch36_p1 + "\n" and len(after_enter) == 29, repr(after_enter))
check("两段正文以单\\n连接而非\\n\\n", join_editor_blocks(["第一段。", "第二段。"]) == "第一段。\n第二段。")
check("显式空段保留空行", join_editor_blocks(["第一段。", "", "第二段。"]) == "第一段。\n\n第二段。")
check("清洗零宽字符与CRLF", join_editor_blocks(["\ufeff第一\u200b段\r\n", ""]) == "第一段\n\n")

print("== extract_qidian_draft_id 草稿 ID 提取 ==")
check("提取 #ccid=101317819269963171",
      extract_qidian_draft_id("https://write.qq.com/portal/booknovels/chaptertmp/CBID/37686967004968009/addType/1.html#ccid=101317819269963171") == "101317819269963171")
check("#ccid=-1 视为新章空 ID",
      extract_qidian_draft_id("https://write.qq.com/portal/booknovels/chaptertmp/CBID/37686967004968009/addType/1.html#ccid=-1") == "")
check("#ccid=new 视为新章空 ID",
      extract_qidian_draft_id("https://write.qq.com/portal/booknovels/chaptertmp/CBID/37686967004968009/addType/1.html#ccid=new") == "")
check("提取 ?draftId=d123",
      extract_qidian_draft_id("https://write.qq.com/draft?draftId=d123") == "d123")

print("== parse_qidian_draft_items 草稿箱条目解析 ==")
parsed_drafts = parse_qidian_draft_items([
    {"id": "-1", "title": "无章节名"},
    {"id": "new", "title": "新建章节"},
    {"id": "", "title": "空ID占位"},
    {"id": "101318668398412295", "title": "第三十七章 招魂纸"},
    {"id": "101318668398412295", "title": "第三十七章 招魂纸（重复）"},
    {"id": "101317819269963171", "title": "第三十六章 谁填的春字四十二"},
    {"id": "999", "title": ""},
])
check("过滤 -1/new/空条目并去重，保留2条真实草稿",
      len(parsed_drafts) == 2
      and [d.chapter_id for d in parsed_drafts] == ["101318668398412295", "101317819269963171"]
      and parsed_drafts[0].title == "第三十七章 招魂纸"
      and all(d.status == "draft" for d in parsed_drafts),
      parsed_drafts)

if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("全部通过")
