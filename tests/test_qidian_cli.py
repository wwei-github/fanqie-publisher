# -*- coding: utf-8 -*-
"""起点 CLI 全量命令与章节装载测试（零依赖）。"""
import subprocess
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


from platforms.qidian.cli import (  # noqa: E402
    attach_qidian_schedule,
    load_qidian_chapters,
)

with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    (d / "001_雨夜.md").write_text("# 第1章 雨夜\n\n第一段 **加粗** 正文。\n\n第二段。", encoding="utf-8")
    (d / "002_雨夜.md").write_text("# 第2章 雨夜\n\n第2章正文内容。", encoding="utf-8")
    (d / "003_黎明.md").write_text("# 第3章 黎明\n\n第3章正文内容。", encoding="utf-8")

    print("== load_qidian_chapters 单章解析、MD 清洗、去重与章号筛选 ==")
    jobs, problems = load_qidian_chapters(d, unique_titles=True, chapters_spec="2-3")
    check("章节筛选 2-3 返回 2 章", len(jobs) == 2 and [j.chapter_num for j in jobs] == ["2", "3"])
    check("重复标题自动去重且保留章号前缀", jobs[0].title == "第2章 雨夜（2）", jobs[0].title)
    check("保留后续唯一标题与章号前缀", jobs[1].title == "第3章 黎明", jobs[1].title)

    jobs_all, _ = load_qidian_chapters(d)
    check("正文清洗掉 Markdown ** 标记且无空行", "**" not in jobs_all[0].body and "\n\n" not in jobs_all[0].body)

    print("== load_qidian_chapters ## 二级标题章文件（第36章实测样式） ==")
    d36 = Path(tmp) / "ch36"
    d36.mkdir()
    (d36 / "036_第三十六章 谁填的春字四十二.md").write_text(
        "## 第三十六章 谁填的春字四十二\n\n二月十二日巳时，青河县县衙后堂气压低得几乎让人喘不过气。",
        encoding="utf-8",
    )
    jobs36, _ = load_qidian_chapters(d36)
    check("第36章解析返回 1 章", len(jobs36) == 1)
    check("第36章 chapter_num == '36'", jobs36[0].chapter_num == "36", jobs36[0].chapter_num)
    check(
        "第36章起点标题保留汉字章前缀",
        jobs36[0].title == "第三十六章 谁填的春字四十二",
        jobs36[0].title,
    )
    check("第36章正文中不含'第三十六章'", "第三十六章" not in jobs36[0].body, jobs36[0].body)
    check(
        "第36章正文从第一段开始",
        jobs36[0].body.startswith("二月十二日巳时"),
        jobs36[0].body,
    )

    print("== load_qidian_chapters 卷模式按卷筛选 ==")
    vd = Path(tmp) / "vols"
    vd.mkdir()
    (vd / "第一卷 初入江湖.md").write_text("# 第1章 出山\n正文一。\n# 第2章 问路\n正文二。\n", encoding="utf-8")
    (vd / "第二卷 风波起.md").write_text("# 第3章 入城\n正文三。\n", encoding="utf-8")
    vjobs, vprobs = load_qidian_chapters(vd, volume_files=True, volume_name="风波起")
    check("按卷筛选只取第二卷", len(vjobs) == 1 and vjobs[0].title == "第3章 入城", vjobs[0].title if vjobs else None)

    print("== attach_qidian_schedule 排期计算 ==")
    sched = attach_qidian_schedule(
        list(jobs_all), schedule_date="2026-12-20", times="08:00,20:00", per_day=2
    )
    check("排期时间格式为 YYYY-MM-DD HH:MM",
          [j.schedule_dt for j in sched] == [
              "2026-12-20 08:00",
              "2026-12-20 20:00",
              "2026-12-21 08:00",
          ],
          str([j.schedule_dt for j in sched]))

print("== CLI qidian 各子命令 -h 冒烟 ==")
for subcmd, expected_flags in (
    (["qidian"], ["probe", "login", "books", "upload"]),
    (["qidian", "probe"], ["--app-path", "--port"]),
    (["qidian", "login"], ["--driver", "--account"]),
    (["qidian", "books"], ["--driver", "--account", "--headless"]),
    (["qidian", "upload"], ["--book-id", "--volume", "--publish", "--schedule", "--wpm-min", "--wpm-max", "--typo-rate", "--resume", "--volume-files"]),
):
    r = subprocess.run(
        [sys.executable, str(ROOT / "fanqie_upload.py"), *subcmd, "-h"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT),
    )
    ok = r.returncode == 0 and all(f in r.stdout for f in expected_flags)
    check(f"{' '.join(subcmd)} -h 参数完整", ok, r.stderr or r.stdout[:200])

if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("全部通过")
