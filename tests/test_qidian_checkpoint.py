# -*- coding: utf-8 -*-
"""断点续打台账存储与精确前缀校验测试（零依赖）。"""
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


from platforms.qidian.checkpoint import (  # noqa: E402
    CheckpointStore,
    QidianCheckpoint,
    evaluate_draft_content,
    evaluate_resume,
    normalize_text,
    text_sha256,
)

with tempfile.TemporaryDirectory() as tmp:
    tmp_dir = Path(tmp)
    cp_path = tmp_dir / ".qidian_checkpoint.json"
    store = CheckpointStore(path=cp_path)

    print("== 缺失与损坏文件容错 ==")
    check("不存在时 load 返回 None", store.load() is None)

    cp_path.write_text("{broken json", encoding="utf-8")
    check("损坏 JSON 返回 None", store.load() is None)

    cp_path.write_text("[]", encoding="utf-8")
    check("顶层非对象返回 None", store.load() is None)

    print("== 原子保存与读取清理 ==")
    body = "第一段内容。\n第二段内容，继续写下去。"
    cp = QidianCheckpoint(
        book_id="bk1001",
        volume="第一卷",
        file="001_开篇.md",
        chapter_num="1",
        title="开篇",
        draft_id="dr9001",
        typed_chars=6,
        text_sha256=text_sha256(body),
        driver_mode="web",
        updated_at="2026-12-15T14:00:00",
    )
    store.save(cp)
    check("断点文件已写入且无 .tmp 残留", cp_path.exists() and not cp_path.with_name(cp_path.name + ".tmp").exists())
    loaded = store.load()
    check("读取还原字段一致", loaded == cp)

    print("== 文本归一化与精确前缀校验 ==")
    check("normalize_text 统一换行与零宽字符",
          normalize_text("甲\r\n乙\u00a0丙\u200b\ufeff") == "甲\n乙 丙")

    action, offset, reason = evaluate_resume(
        loaded, book_id="bk1001", volume="第一卷", file_name="001_开篇.md",
        target_body=body, editor_body="第一段内容。\r\n第二",
    )
    check("精确前缀命中返回 resume 与归一化长度", action == "resume" and offset == len("第一段内容。\n第二"))

    action_full, offset_full, _ = evaluate_resume(
        loaded, book_id="bk1001", volume="第一卷", file_name="001_开篇.md",
        target_body=body, editor_body="第一段内容。\r\n第二段内容，继续写下去。\u200b",
    )
    check("完整匹配返回 complete", action_full == "complete" and offset_full == len(normalize_text(body)))

    action_empty, offset_empty, _ = evaluate_resume(
        loaded, book_id="bk1001", volume="第一卷", file_name="001_开篇.md",
        target_body=body, editor_body="",
    )
    check("编辑器为空返回 fresh", action_empty == "fresh" and offset_empty == 0)

    action_mismatch_meta, _, _ = evaluate_resume(
        loaded, book_id="bk1002", volume="第一卷", file_name="001_开篇.md",
        target_body=body, editor_body="第一段",
    )
    check("书号不匹配返回 fresh", action_mismatch_meta == "fresh")

    action_sha_changed, _, _ = evaluate_resume(
        loaded, book_id="bk1001", volume="第一卷", file_name="001_开篇.md",
        target_body=body + "新增了一句", editor_body="第一段内容。",
    )
    check("本地原稿已变化返回 conflict", action_sha_changed == "conflict")

    action_edited, _, _ = evaluate_resume(
        loaded, book_id="bk1001", volume="第一卷", file_name="001_开篇.md",
        target_body=body, editor_body="第一段被人改过的内容。",
    )
    check("线上编辑区被人为改过返回 conflict", action_edited == "conflict")

    print("== 无断点草稿正文直接比对 evaluate_draft_content ==")
    dc_fresh = evaluate_draft_content(body, "")
    check("空正文返回 fresh", dc_fresh[:3] == ("fresh", 0, 0), str(dc_fresh))
    dc_full = evaluate_draft_content(body, "第一段内容。\r\n第二段内容，继续写下去。\u200b")
    check("完全一致返回 complete", dc_full[:3] == ("complete", len(normalize_text(body)), 0), str(dc_full))
    dc_resume = evaluate_draft_content(body, "第一段内容。\n第二")
    check("严格前缀返回 resume", dc_resume[:3] == ("resume", len("第一段内容。\n第二"), 0), str(dc_resume))

    ch37_target = "最后留在桌上的，是那本从私盐仓黑漆铁盒里起获的暗账。白日里他们光顾着核对前面十七名苦力的去向和银钱账目。"
    ch37_dirty = "最后留在桌上的，是那本从私盐仓黑漆铁盒里起获的暗账。bai白日里他们光顾着核对qian"
    dc_trim = evaluate_draft_content(ch37_target, ch37_dirty)
    prefix_ok = "最后留在桌上的，是那本从私盐仓黑漆铁盒里起获的暗账。"
    check("尾部少量脏残留（17字）返回 trim_resume 与精确偏移",
          dc_trim[:3] == ("trim_resume", len(prefix_ok), 17), str(dc_trim))
    dc_bad = evaluate_draft_content(ch37_target, "第一段被人彻底重写的完全不同长文本内容超过二十个字符。")
    check("大段内容分歧返回 conflict", dc_bad[0] == "conflict", str(dc_bad))

    store.clear()
    check("clear() 后文件已移除", not cp_path.exists())
    store.clear()
    check("重复 clear() 幂等", True)

if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("全部通过")
