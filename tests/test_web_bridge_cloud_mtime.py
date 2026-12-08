# -*- coding: utf-8 -*-
"""云盘同步目录的容错：读不到修改时间就跳过，不能整批崩。

## 为什么需要这条守卫

Google Drive / OneDrive / iCloud 的桌面客户端会把云端文件同步成一个普通本地
目录——所以它们**不需要专门的数据源支持**，现有代码直接就能读（2026-12 实测
本机 Google Drive 同步目录，is_dir / iterdir / stat / read_text 全部正常）。

但这类目录有一个本地目录没有的特性：**「仅在线」占位文件在下载到本地之前，
``stat()`` 会抛 OSError**。盘符断开时还可能抛 OverflowError / ValueError。

Tk 版和 CLI 早就各自兜住了这一点：
  · ``fanqie_gui._apply_date_filter``（约 3339 行）
  · ``fanqie_upload.apply_cli_filters.mtime_ok``（约 5306 行）

WebView 版最初漏了，一个占位文件就能让整次扫描/上传裸崩——用户看到的是
「点了没反应」。这条测试把两个入口的行为钉成一致：**告警、跳过、继续**。

运行:  python tests/test_web_bridge_cloud_mtime.py
"""
import sys
from datetime import datetime
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web" / "bridge"))

import api  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


class FakePath:
    """只实现 stat() 的假路径：模拟云盘「仅在线」占位文件。

    mtime=None 表示 stat 抛 OSError（未下载完）；float 表示正常。
    """

    def __init__(self, name, mtime=None, err=OSError):
        self.name = name
        self._mtime = mtime
        self._err = err

    def stat(self):
        if self._mtime is None:
            raise self._err("文件尚未下载到本地")
        return type("_St", (), {"st_mtime": self._mtime})()


print("== 占位文件（stat 抛 OSError）被跳过，不中断 ==")
normal = FakePath("第1章_开端.md", mtime=datetime(2026, 5, 1).timestamp())
placeholder = FakePath("第2章_未下载.md", mtime=None)
files = [normal, placeholder]
parsed = [("1", "开端", "正文一"), ("2", "未下载", "正文二")]

out_files, out_parsed = api._filter_by_mtime(files, parsed, None, "2026-01-01")
check("坏文件被跳过", len(out_files) == 1, f"实际 {len(out_files)}")
check("剩下的是好文件", out_files[0] is normal)
check("parsed 跟着对齐", out_parsed == [("1", "开端", "正文一")], str(out_parsed))

print("== stat 抛其它异常也兜住（盘符断开 / 越界 mtime） ==")
for err in (OverflowError, ValueError, PermissionError):
    bad = FakePath("x.md", mtime=None, err=err)
    f, p = api._filter_by_mtime([bad], [("1", "x", "")], None, "2026-01-01")
    check(f"{err.__name__} 不导致崩溃", len(f) == 0, f"实际 {len(f)}")

print("== files / parsed 始终一一对齐 ==")
mixed = [normal, placeholder, FakePath("第3章.md", mtime=datetime(2026, 6, 1).timestamp())]
ps = [("1", "a", ""), ("2", "b", ""), ("3", "c", "")]
f, p = api._filter_by_mtime(mixed, ps, None, "2026-01-01")
check("两个列表长度一致", len(f) == len(p), f"{len(f)} vs {len(p)}")
check("筛掉的是占位文件", [x.name for x in f] == ["第1章_开端.md", "第3章.md"],
      str([x.name for x in f]))

print("== 时间窗筛选本身仍然正确 ==")
old = FakePath("old.md", mtime=datetime(2025, 1, 1).timestamp())
new = FakePath("new.md", mtime=datetime(2026, 6, 1).timestamp())
ps2 = [("1", "old", ""), ("2", "new", "")]
f, p = api._filter_by_mtime([old, new], ps2, None, "2026-01-01")
check("晚于筛选只留新文件", [x.name for x in f] == ["new.md"], str([x.name for x in f]))
f, p = api._filter_by_mtime([old, new], ps2, "2026-01-01", None)
check("早于筛选只留旧文件", [x.name for x in f] == ["old.md"], str([x.name for x in f]))

print("== 源码级：两处调用点都走同一个辅助函数 ==")
src = (ROOT / "web" / "bridge" / "api.py").read_text(encoding="utf-8")
calls = src.count("_filter_by_mtime(files, parsed,")
check("scan_chapters 与 _parse_for_run 都走它", calls == 3, f"实际 {calls} 处（1 处定义 + 2 处调用）")
check("不再有裸 st_mtime 调用",
      src.count("p.stat().st_mtime") == 1,
      f"实际 {src.count('p.stat().st_mtime')} 处（应只在辅助函数里）")

print("== 核心 get_md_files：占位文件的 is_file() 抛错也要跳过 ==")
# 这一层比日期筛选更早——get_md_files 里 item.is_file() 就会 stat。
# 原先裸写，一个云盘占位文件就让整次扫描在列表推导处炸掉。
import tempfile  # noqa: E402
import fanqie_upload as fu  # noqa: E402

d = Path(tempfile.mkdtemp())
(d / "第1章_开端.md").write_text("# 开端\n\n正文。\n", encoding="utf-8")
(d / "第2章_继续.md").write_text("# 继续\n\n正文。\n", encoding="utf-8")
bad = d / "第3章_未下载.md"
bad.write_text("x", encoding="utf-8")

_real_stat = Path.stat


def _fake_stat(self, *a, **k):
    if self.name == bad.name:
        raise OSError("文件尚未下载到本地")
    return _real_stat(self, *a, **k)


Path.stat = _fake_stat
try:
    got = fu.get_md_files(d)
    names = sorted(p.name for p in got)
    check("占位文件被跳过，其余两个照常返回", names == ["第1章_开端.md", "第2章_继续.md"],
          str(names))
    check("不抛异常", True)
finally:
    Path.stat = _real_stat

print()
if FAIL:
    print(f"FAILED {FAIL}")
    sys.exit(1)
print(f"全部通过（{PASS} 断言）")
