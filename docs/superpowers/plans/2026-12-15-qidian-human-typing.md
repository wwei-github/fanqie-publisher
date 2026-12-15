# 起点「作家助手」拟人逐字投稿实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为仓库新增起点「作家助手」全流程拟人逐字批量投稿能力：读取本地章节文件 → 后台接管桌面端（CDP 不可用时自动降级 `write.qq.com`）→ 选书选卷新建文章 → 严格真人手速逐字输入（含四层节奏、CDP 中文 IME、A/B/C 偶发错字回删、段级 DOM 校验）→ 自动/定时发布与批末对账，接入 CLI 与 WebView 界面。

**Architecture:** 起点核心独立放在 `platforms/qidian/`，直接复用 `fanqie_upload.py` 现有平台无关解析/筛选/排期/原子写工具而不重复实现；底层通过 `QidianDriver` 抽象统一 Electron CDP 桌面端与 Playwright 网页版，`HumanTyper` / `CheckpointStore` / `SleepInhibitor` / `QidianRunner` 与前端 `web/bridge/api.py` 全部面向该抽象解耦。

**Tech Stack:** Python 3.10+、`playwright`（含 `CDPSession`）、可选 `pypinyin`（无依赖内置降级）、React + TypeScript + Arco Design（WebView 界面）。

## Global Constraints

- **Python 3.10 兼容**：严禁使用 PEP 701 同款引号嵌套 f-string、`except*` 等 3.11/3.12+ 语法（由 `tests/test_py310_compat.py` 守卫）。
- **零外部测试框架**：所有 `tests/test_*.py` 必须能直接用 `.venv/bin/python tests/test_xxx.py` 独立执行，失败退出码非 0。
- **不重复核心实现**：复用 `fanqie_upload.py` 的 `get_md_files`、`parse_md_file`、`parse_volume_files`、`strip_md_formatting`、`parse_chapter_spec`、`filter_by_chapter_spec`、`deduplicate_titles`、`compute_schedule`、`validate_times`、`compress_chapter_nums`、`log_fail_list`、`RENAME_RETRIES`、`RENAME_BACKOFF_S`、`SCRIPT_DIR`、`logger`。
- **单向依赖与薄适配层**：`web/bridge/api.py` 不出现起点 URL、选择器、打字循环或重试策略；起点所有中文 UI 文案集中于 `platforms/qidian/vocab.py` 并由 `get_state().vocab` 下发。
- **默认人类真实手速**：默认 `wpm_min=60`、`wpm_max=150`、`typo_rate=0.01`、`ime_mode="char"`（1 字 1 上屏）、`prevent_sleep=True`。
- **两道发布防线与失败即止**：绝不以弹窗消失判成功；`publish` / `schedule` 单章确认失败立即中止整批不跳章；批末拉取真实章节列表对账。
- **静态检查与产物同步**：每次提交通过 `pyflakes`；修改 `web/` 后必须运行 `cd web && npm run build` 同步 `web/dist`。

---

## 文件结构总览

| 阶段 | 文件 | 职责 |
| ---- | ---- | ---- |
| Phase 1 | `platforms/__init__.py` | 顶层平台包标识 |
| Phase 1 | `platforms/qidian/__init__.py` | 起点包导出接口与公共常量 |
| Phase 1 | `platforms/qidian/vocab.py` | 起点中文文案、默认配置、参数校验规范化 |
| Phase 1 | `platforms/qidian/power.py` | 跨平台防休眠上下文管理器 `SleepInhibitor` |
| Phase 1 | `platforms/qidian/checkpoint.py` | 断点台账 `.qidian_checkpoint.json` 原子读写与前缀校验 |
| Phase 1 | `platforms/qidian/human_typer.py` | 拟人打字机引擎 `HumanTyper`、`CadenceModel`、`TypoInjector` |
| Phase 0 | `platforms/qidian/probe.py` | 本机客户端探测与 `--remote-debugging-port` 可用性检测 |
| Phase 2 | `platforms/qidian/driver_base.py` | `QidianDriver` 抽象协议定义 |
| Phase 2 | `platforms/qidian/selectors.py` | 桌面端/网页版选择器与接口匹配规则（由 Phase 0 实机输出固化） |
| Phase 2 | `platforms/qidian/driver_electron.py` | Electron CDP 接管驱动实现 |
| Phase 2 | `platforms/qidian/driver_web.py` | `write.qq.com` 网页版兜底驱动实现 |
| Phase 2 | `platforms/qidian/runner.py` | 批量发布编排器（断点恢复、段级校对、暂停/秒级保存、批末对账） |
| Phase 3 | `fanqie_upload.py` | 新增 `qidian` CLI 子命令组（`probe` / `login` / `books` / `upload`） |
| Phase 3 | `web/bridge/api.py` | 薄桥接方法（起点状态、探测、登录、拉书、打字运行、暂停/停止保存） |
| Phase 3 | `web/src/` & `web/dist/` | 平台切换器、起点面板、拟人打字设置与实时码字仪表盘 |

---

### Task 1: 创建开发分支、忽略断点文件并提交实施计划

**Files:**
- Modify: `.gitignore`
- Create: `docs/superpowers/plans/2026-12-15-qidian-human-typing.md`

- [x] **Step 1: 创建并切换分支**
  `git checkout -b feat/qidian-human-typing`
- [x] **Step 2: 更新 `.gitignore` 增加 `.qidian_checkpoint.json`**
- [x] **Step 3: 写入本实施计划并提交**
  `git add .gitignore docs/superpowers/plans/2026-12-15-qidian-human-typing.md`
  `git commit -m "docs(qidian): 添加起点拟人投稿实施计划并忽略断点文件"`

---

### Task 2: 词表、默认配置与参数规范化（`platforms/qidian/vocab.py`）

**Files:**
- Create: `platforms/__init__.py`
- Create: `platforms/qidian/__init__.py`
- Create: `platforms/qidian/vocab.py`
- Test: `tests/test_qidian_vocab.py`

**Interfaces:**
- Produces: `QIDIAN_WEB_URL`, `QIDIAN_CHECKPOINT_FILE_NAME`, `QIDIAN_AUTH_FILE_PREFIX`, `QIDIAN_DEFAULT_CONFIG`, `QIDIAN_MODE_SPEC`, `QIDIAN_VOCAB`, `normalize_qidian_config(raw: dict | None) -> dict`

- [x] **Step 1: 编写失败测试 `tests/test_qidian_vocab.py`**
  覆盖默认配置值（`wpm_min=60`, `wpm_max=150`, `typo_rate=0.01`, `ime_mode="char"`, `prevent_sleep=True`）、布尔值防误判、上下限钳位、`wpm_min > wpm_max` 修正、非法枚举值回退以及 `QIDIAN_VOCAB` 必要键完整性。
- [x] **Step 2: 运行 `.venv/bin/python tests/test_qidian_vocab.py` 确认因模块缺失失败**
- [x] **Step 3: 实现 `platforms/__init__.py`、`platforms/qidian/vocab.py`、`platforms/qidian/__init__.py`**
- [x] **Step 4: 运行 `.venv/bin/python tests/test_qidian_vocab.py` 与 `pyflakes` 确认全绿**
- [x] **Step 5: 提交 `feat(qidian): 添加起点词表、默认配置与参数规范化`**

---

### Task 3: 跨平台防休眠管理器（`platforms/qidian/power.py`）

**Files:**
- Create: `platforms/qidian/power.py`
- Test: `tests/test_qidian_power.py`

**Interfaces:**
- Produces: `SleepInhibitor(enabled=True, platform=None, popen_fn=None, windll_fn=None, pid=None)`，支持同步 `with` 与异步 `async with`、`.start()`, `.stop()`, `.active`

- [x] **Step 1: 编写失败测试 `tests/test_qidian_power.py`**
  注入 fake `popen_fn` 与 `windll_fn`，覆盖 macOS `caffeinate -i -w <pid>` 启停与异常释放、命令缺失降级、Windows `SetThreadExecutionState` 启停、禁用/Linux 空操作、`async with` 与幂等 `stop()`。
- [x] **Step 2: 运行 `.venv/bin/python tests/test_qidian_power.py` 确认失败**
- [x] **Step 3: 实现 `platforms/qidian/power.py`**
- [x] **Step 4: 运行 `.venv/bin/python tests/test_qidian_power.py` 与 `pyflakes` 确认通过**
- [x] **Step 5: 提交 `feat(qidian): 添加跨平台防休眠上下文管理器`**

---

### Task 4: 断点续打台账与精确前缀校验（`platforms/qidian/checkpoint.py`）

**Files:**
- Create: `platforms/qidian/checkpoint.py`
- Test: `tests/test_qidian_checkpoint.py`

**Interfaces:**
- Consumes: `fanqie_upload.RENAME_RETRIES`, `fanqie_upload.RENAME_BACKOFF_S`, `fanqie_upload.SCRIPT_DIR`
- Produces: `normalize_text(text)`, `text_sha256(text)`, `QidianCheckpoint`, `CheckpointStore`, `evaluate_resume(...) -> tuple[str, int, str]`

- [x] **Step 1: 编写失败测试 `tests/test_qidian_checkpoint.py`**
  覆盖原子写/读/删、损坏 JSON 容错、精确前缀匹配返回 `("resume", offset, msg)`、完整匹配返回 `("complete", ...)`、SHA 变化或编辑区被改写返回 `("conflict", 0, ...)`、富文本 `\r\n`/`\u00a0`/`\u200b` 归一化。
- [x] **Step 2: 运行 `.venv/bin/python tests/test_qidian_checkpoint.py` 确认失败**
- [x] **Step 3: 实现 `platforms/qidian/checkpoint.py`**
- [x] **Step 4: 运行 `.venv/bin/python tests/test_qidian_checkpoint.py` 与 `pyflakes` 确认通过**
- [x] **Step 5: 提交 `feat(qidian): 添加断点续打台账与前缀安全校验`**

---

### Task 5: 拟人打字机引擎（`platforms/qidian/human_typer.py`）

**Files:**
- Create: `platforms/qidian/human_typer.py`
- Test: `tests/test_qidian_human_typer.py`

**Interfaces:**
- Produces: `is_cjk`, `char_to_pinyin`, `TypingConfig`, `TypingProgress`, `TypingResult`, `CadenceModel`, `HumanTyper`

- [x] **Step 1: 编写失败测试 `tests/test_qidian_human_typer.py`**
  构造模拟 `FakeCDPEditor` 维护组合缓冲与文本缓冲并拦截任何 `paste` 事件，验证：400 字含 A/B/C 三类错字回删后 100% 精确还原；800 字默认手速（60～150 字/分）非均匀右偏分布与长思考/标点/段落停顿；标题模式零错字；断点 `start_offset` 续打；暂停恢复与取消立即返回 `stopped`。
- [x] **Step 2: 运行 `.venv/bin/python tests/test_qidian_human_typer.py` 确认失败**
- [x] **Step 3: 实现 `platforms/qidian/human_typer.py`**
- [x] **Step 4: 运行 `.venv/bin/python tests/test_qidian_human_typer.py` 与 `pyflakes` 确认通过**
- [x] **Step 5: 提交 `feat(qidian): 实现拟人打字机引擎与 CDP IME 错字回删模拟`**

---

### Task 6: Phase 0 实机探测与 `qidian probe` 子命令

**Files:**
- Create: `platforms/qidian/probe.py`
- Modify: `platforms/qidian/__init__.py`
- Modify: `fanqie_upload.py`
- Test: `tests/test_qidian_probe.py`

**Interfaces:**
- Produces: `find_qidian_app_candidates`, `probe_cdp_port`, `probe_qidian_desktop`, `format_probe_report`, `cmd_probe`
- CLI: `python fanqie_upload.py qidian probe [--app-path PATH] [--port 9223] [--timeout 10] [--keep-open]`

- [x] **Step 1: 编写失败测试 `tests/test_qidian_probe.py`**
  覆盖 macOS `.app` 扫描、无客户端回退 `web`、CDP 端口无响应回退 `web` 并清理进程、CDP 正常返回 `electron`、以及 `qidian -h` / `qidian probe -h` CLI 帮助输出。
- [x] **Step 2: 运行 `.venv/bin/python tests/test_qidian_probe.py` 确认失败**
- [x] **Step 3: 实现 `platforms/qidian/probe.py` 并接入 `fanqie_upload.py`**
- [x] **Step 4: 运行 `.venv/bin/python tests/test_qidian_probe.py` 与 `pyflakes` 确认通过**
- [x] **Step 5: 提交 `feat(qidian): 添加 Phase 0 客户端 CDP 探测与 qidian probe 命令`**

---

### Task 7: 阶段回归验证与本机 Phase 0 实机探测

- [x] **Step 1: 运行全仓 `tests/test_*.py`、工具自检、CLI `-h` 冒烟与 `pyflakes`**
- [x] **Step 2: 在本机运行 `.venv/bin/python fanqie_upload.py qidian probe` 获取真实探测结果**
- [x] **Step 3: 根据实测探测结论细化并执行后续 Phase 2（`driver_base.py` / `selectors.py` / `driver_electron.py` 或 `driver_web.py` / `runner.py`）与 Phase 3（`qidian login/books/upload` + WebView 平台切换与仪表盘）**

---

### Phase 2 与 Phase 3 规划摘要（将在 Phase 0 实机探测后展开具体代码与选择器细节）

- **Task 8 (`driver_base.py` + `selectors.py`)**：定义 `QidianDriver` 抽象契约，固化 Phase 0 探测得到的真实 DOM 选择器与接口路径模式。
- **Task 9 (`driver_electron.py` / `driver_web.py`)**：按 Phase 0 实测结论实现对应驱动及 `write.qq.com` 兜底驱动（隔离 `.auth_qidian*.json`）。
- **Task 10 (`runner.py`)**：实现 `QidianRunner` 批量编排（断点恢复、段级回读纠偏、暂停/继续/停止保存、单章提交确认、不可逆失败即止、批末对账、`SleepInhibitor` 包裹）及 `tests/test_qidian_runner.py`。
- **Task 11 (`fanqie_upload.py`)**：接入 `qidian login` / `qidian books` / `qidian upload` 全量参数与调用契约测试。
- **Task 12 (`web/bridge/api.py` + `web/src/` + `web/dist/`)**：接入顶栏平台切换、起点配置/断点条/实时码字仪表盘，保持薄桥接守卫通过并重建 `web/dist`，更新 `README.md` 并完成全仓回归。
