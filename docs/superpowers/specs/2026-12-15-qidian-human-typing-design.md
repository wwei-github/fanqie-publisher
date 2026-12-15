# 起点「作家助手」拟人逐字投稿设计方案

> 日期：2026-12-15  
> 状态：待用户审阅确认

---

## 1. 背景、目标与范围边界

### 1.1 背景与目标

当前仓库仅支持向番茄小说「作家助手」网页版批量投稿，且正文录入采用整章剪贴板粘贴（`ClipboardEvent('paste')`）。新增需求希望打通面向起点（阅文集团）的**全流程拟人逐字投稿**链路：

1. **读取本地文件**：复用现有单章（`.md` / `.txt`）与按卷解析逻辑，提取章节号、标题与纯文本正文。
2. **打开 / 接管起点作家助手**：优先通过调试协议接管本机「作家助手」桌面客户端（Electron）；若实机探测发现客户端封死调试端口，则自动降级到 Playwright 托管浏览器访问阅文作家专区网页版（`https://write.qq.com/`，与桌面端同账号实时云同步），确保**后台运行、不霸占用户鼠键焦点**。
3. **选书 / 选卷并新建章节**：在目标作品与目标分卷下新建章节，严格确认编辑器标题框与正文区均为空白后再开始录入。
4. **拟人逐字敲入**：严格模拟真实人类码字手速（默认 **60～150 字/分**，单章 2000～3000 字约 20～40 分钟），通过 CDP 输入法事件逐字敲击，包含章节内速度漂移、对数正态字符间隔、标点/换行停顿、长思考停顿以及可选的偶发错字回删。
5. **文本识别与零差错校验**：在输入过程中按段回读编辑器 DOM 实际内容，整章结束后全量逐字比对，确认 100% 匹配本地原稿后才进入提交阶段。
6. **自动发布 / 定时发布与双道防线核对**：支持存草稿、立即发布、定时发布，并在单章提交确认与批末真实章节列表对账两道防线上延续「失败即中止整批、绝不跳章继续」的核心原则。

### 1.2 运行平台与集成边界

- **目标系统**：以 **macOS** 为主运行环境，架构与底层接口预留 **Windows** 扩展点。
- **入口接入**：采用统一多平台架构，接入现有 CLI（`fanqie_upload.py qidian ...`）与 WebView 界面（`fanqie_web.py` + `web/`）。
- **Tk GUI 范围说明**：传统 Tk 界面（`fanqie_gui.py`）本期不同步新增起点界面，保持其现有番茄功能与全部守卫测试不受影响；`tests/test_entrypoint_parity.py` 针对番茄能力的契约维持不变。

### 1.3 显式非目标

- **不绕过安全与验证机制**：遇到未登录、会话失效、滑块/图形验证码或设备风控弹窗时，一律暂停并提示用户在窗口内人工完成验证，绝不尝试自动破解或绕过。
- **不篡改客户端二进制**：不修改或重打包起点「作家助手」Electron 安装包/Fuses；若官方桌面端禁用 `--remote-debugging-port`，直接走已确定的 `write.qq.com` 网页版兜底驱动。
- **不做无校验的盲打与剪贴板注入**：全程禁止使用 `paste` / 剪贴板写入正文，也不采用无法读回编辑器内容、只能霸占前台窗口的系统级盲打方案作为默认路径。

---

## 2. 整体架构与模块边界

### 2.1 包结构设计

`fanqie_upload.py` 目前已约 9,000 行且深度耦合番茄平台 DOM 与接口。起点功能以独立包 `platforms/qidian/` 组织，每个模块单一职责、边界清晰：

```text
platforms/
  __init__.py
  qidian/
    __init__.py          # 对外暴露公共入口、版本与默认配置常量
    vocab.py             # 起点界面与 CLI 共用的中文文案、按钮名、提示语（单一文案源）
    driver_base.py       # QidianDriver 抽象协议（统一桌面端与网页版接口）
    driver_electron.py   # 主驱动：探测/启动桌面端(--remote-debugging-port) + connect_over_cdp
    driver_web.py        # 兜底驱动：Playwright 托管 Chromium 访问 write.qq.com
    selectors.py         # 桌面端与网页版 DOM 选择器、接口匹配规则（由 Phase 0 探测固化）
    human_typer.py       # 拟人打字机引擎 HumanTyper 与错字注入器 TypoInjector
    checkpoint.py        # 断点续打台账读写（.qidian_checkpoint.json，原子写）
    power.py             # 跨平台防休眠上下文管理器 SleepInhibitor
    runner.py            # 批量发布编排器（单章闭环、断点恢复、暂停/停止、双道防线对账）
    probe.py             # Phase 0 实机探测工具（路径、CDP 可用性、DOM/接口诊断导出）
```

### 2.2 复用现有核心能力（禁止重复实现）

为了严守仓库「同一个能力只写一份」约定（`tests/test_no_duplicate_logic.py`），起点引擎直接复用 `fanqie_upload.py` 中与平台无关的基础函数，不在 `platforms/qidian/` 内复制：

| 能力域 | 复用的现有符号（来源：`fanqie_upload.py`） | 说明 |
| ------ | ---------------------------------------- | ---- |
| 章节扫描与排序 | `get_md_files`、`natural_sort_key` | 保持中文章节名排序与自然序一致 |
| 单章 / 按卷解析 | `parse_md_file`、`parse_volume_files`、`strip_md_formatting` | 支持单章文件与「一文件一卷」两种组织形式 |
| 筛选与标题去重 | `parse_chapter_spec`、`filter_by_chapter_spec`、`deduplicate_titles` | 与番茄共用同一章节筛选语法与日期筛选语义 |
| 排期与补传摘要 | `compute_schedule`、`validate_times`、`compress_chapter_nums`、`log_fail_list` | 排期计算与失败章号区间压缩保持统一口径 |
| 原子写与日志 | `RENAME_RETRIES`、`RENAME_BACKOFF_S`、`logger` | 复用 Windows 换名退避常量与统一日志管线 |

### 2.3 统一驱动抽象与 Phase 0 降级决策树

`driver_base.py` 定义 `QidianDriver` 抽象协议，封装以下原子操作并暴露底层 `Playwright Page` 与 `CDPSession`：

- `connect() / close() / is_alive()`：建立连接、优雅释放及探活
- `check_login() / wait_for_manual_auth()`：检测登录与风控状态，必要时等待人工处理
- `list_books() / list_volumes(book_id)`：拉取作品与分卷列表
- `open_new_chapter(book_id, volume_name)`：进入目标卷的新建章节编辑器
- `open_draft(book_id, draft_id)`：打开已有草稿用于断点续打
- `read_title() / read_body() / read_word_count()`：从编辑器 DOM 精确回读当前标题、正文原文与字数
- `clear_title()`：仅在标题回读不匹配时清空重写
- `save_draft() -> draft_id`：触发草稿保存并返回草稿标识
- `publish_now() / schedule_publish(publish_dt)`：执行立即发布或定时发布并返回单章提交证据
- `fetch_chapter_list(book_id, volume_name)`：拉取平台/客户端真实章节与排期列表用于批末对账

**驱动选择与 Phase 0 决策流程**：

```text
启动 probe / runner (driver="auto")
   │
   ├─► 查找本机起点「作家助手」路径（macOS: /Applications/作家助手.app 等，或 config 指定路径）
   │      │
   │      ├─ 未找到客户端 ─────────────────────────────────────────┐
   │      │                                                        ▼
   │      └─ 找到客户端 ─► 以独立 user-data-dir + --remote-debugging-port 启动
   │                         │
   │                         ├─ /json/version 响应 & CDP 可接管编辑器页面
   │                         │      └─► 锁定 driver = "electron" (ElectronCDPDriver)
   │                         │
   │                         └─ 端口未监听 / 被 Electron Fuses 禁用 ────┐
   │                                                                  ▼
   └─────────────────────────────────────────────────► 明确日志告知原因并切换 driver = "web"
                                                       (QidianWebDriver -> write.qq.com)
```

无论最终运行于 `electron` 还是 `web`，两者向 `HumanTyper` 与 `QidianRunner` 提供的均是标准的 `Page` + `CDPSession` + `QidianDriver` 接口，上层打字机、断点续打、防休眠、编排器和前端界面 100% 复用。

---

## 3. 拟人打字机引擎（`HumanTyper`）设计

### 3.1 速度校准与四层时间调制模型

默认配置锚定**严格真实人类手速**：`wpm_min = 60`、`wpm_max = 150`（字/分），单章 2000～3000 字预计耗时 20～40 分钟；同时所有参数均可通过配置或 CLI 覆盖。

为避免均匀分布（`random.uniform`）带来的机械匀速特征，单字耗时由以下**四层模型**叠加计算：

1. **章节基线 + 缓慢状态漂移（AR(1) 随机游走）**：
   - 章节开始时在 `[wpm_min, wpm_max]` 内采样基准速度 $v_0$（换算为基准单字间隔 $b_0 = 60 / v_0$ 秒）。
   - 每敲完 80～150 字更新一次当前阶段速度（受均值回归系数约束保持在配置区间内），模拟「思路顺畅时提速、卡壳或斟酌时放慢」的自然起伏。
2. **字符 / 按键级对数正态分布（Log-Normal）抖动**：
   - 每个汉字的按键/上屏基础耗时由对数正态分布生成（典型偏态分布：多数敲击紧凑，少数拉长），并设置单字最小/最大毫秒钳位防止极端长尾。
3. **语境结构停顿**：
   - 句内标点（`，`、`、`、`；`、`：`）：附加 **0.3s ～ 0.9s** 停顿；
   - 句末标点（`。`、`？`、`！`、`……`、`”`）：附加 **0.7s ～ 2.2s** 停顿；
   - 自然段换行（`\n`）：附加 **1.5s ～ 4.5s** 停顿；
   - 中英文/数字切换边界：附加 **80ms ～ 180ms** 切换反应延迟。
4. **长思考停顿**：
   - 按泊松近似间隔（平均每 250～500 字触发一次）插入 **5s ～ 18s** 的思考停顿，模拟作者构思下文或短暂休息。

### 3.2 底层 CDP 事件模拟（全程无剪贴板）

所有输入事件均通过 Playwright 获取的 `CDPSession` 直接发往目标页面，**不调用 `ClipboardEvent('paste')`、不读写系统剪贴板、不抢占系统前台焦点**：

- **中文汉字（默认「1 字 1 上屏」模式）**：
  - 使用轻量纯 Python 库 `pypinyin`（设为可选依赖，缺失时降级为模拟合法字母序列）获取当前汉字的全拼字母序列（如「他」→ `["t", "a"]`）。
  - 按真人单键敲击节奏依次发送 `Input.imeSetComposition`：
    - 第 1 键：发送 `text="t", selectionStart=1, selectionEnd=1`（编辑器收到 `compositionstart` 与 `compositionupdate`）；
    - 后续键：累加组合串 `text="ta", selectionStart=2, selectionEnd=2`；
    - 选词短顿（约 60～160ms）后，调用 `Input.insertText(text="他")` 结束本次组合并精确上屏（触发 `compositionend`）。
  - 这样既在编辑器事件流中完整呈现了输入法拼写过程，又由 `insertText` 确定最终字符，**完全不受本机系统输入法词库、云候选排序或简繁状态干扰**。
  - 配置结构同时预留 `ime_mode = "char" | "word_mix"` 字段（默认 `"char"`，即逐字敲入）。
- **英文 / 数字 / 标点 / 回车 / 退格**：
  - 使用 `Input.dispatchKeyEvent` 发送成对的 `rawKeyDown` / `keyDown` 与 `keyUp`（换行发送 `Enter`，回删发送 `Backspace`，中文标点通过 `dispatchKeyEvent` 或 `insertText` 按编辑器兼容性择优发送）。

### 3.3 偶发错字与回删机制（`TypoInjector`）

默认错字触发率 `typo_rate = 0.01`（约 0.8%～1.5% 可调，设为 `0` 即关闭）。为保证安全与自然度，**仅在正文安全区汉字上触发**（自动跳过标题、标点、数字/英文以及每段首尾 2 字）：

- **类型 A（拼音误敲即改，占比 60%）**：在 `imeSetComposition` 拼音拼写过程中敲入键盘邻键错字母（如 `zhon` 误敲为 `zhoi`），停顿 150～300ms 后用退格修正组合串再正确上屏。
- **类型 B（误选同音/近形字立即回删，占比 30%）**：从内置常见易混字映射表（如 `的/得/地`、`在/再`、`他/她/它`、`做/作`、`像/象` 等）中选一错字上屏，停顿 250～600ms 后发送 `Backspace` 删除，再重敲正确汉字。
- **类型 C（延迟 1 字察觉回删，占比 10%）**：误选易混字上屏后继续敲入下一个正确汉字，随即停顿 300～700ms，连续发送 2 次 `Backspace` 删掉两个字，再按顺序重敲这两个字。

### 3.4 文本识别与零差错回读校验

由于驱动层持有编辑器的真实 DOM 句柄，程序**无需截图或 OCR** 即可 100% 精确识别已敲入的每一个字符：

1. **标题录入与校验**：标题同样通过 `HumanTyper` 逐字敲入（强制关闭错字注入，节奏可略快于正文）。输入完成后立即调用 `driver.read_title()` 回读比对；若不匹配，清空标题框并重试（最多 3 次），仍不一致则抛错停下。
2. **段落级回读校验与局部自愈**：
   - 每敲完一个自然段（或连续超过 50 字的长段），调用 `driver.read_body()` 读取编辑器当前全文（做标准化换行整理，保留真实文字），校验其与目标正文前缀的一致性。
   - 若完全一致：立即回调进度 `(typed_chars, total_chars, live_wpm, eta_seconds)` 并触发断点落盘。
   - 若发现吞字、重复或回删多删导致末尾局部不一致：定位最后一致位置，若偏差仅在当前段末尾且可安全补齐/退格修正，自动执行局部纠偏后再次回读；若出现大段错乱或连续 2 次纠偏失败，立即暂停报错，绝不带着错字继续敲完。
3. **发布前整章终检**：全章敲完后再次调用 `driver.read_body()` 与预处理后的目标全文做逐字比对，100% 一致方允许进入保存草稿或发布动作。

---

## 4. 全流程批量发布、断点续打、防休眠与结果核对

### 4.1 批量与单章执行流程

```text
[1. 批次前置]
  开启 SleepInhibitor(防休眠)
  ──► 连接 QidianDriver (Electron CDP 或 Web 兜底)
  ──► 检查登录态与风控（若未登录或有滑块验证，暂停等人工完成后继续）
  ──► 校验目标 book_id 与目标分卷存在

[2. 逐章循环]
  读取断点台账 .qidian_checkpoint.json
  ──► 若命中同一本书、同一章节文件且 draft_id 有效：
        打开草稿 ─► 回读编辑器文本
        ├─ 是本地原稿精确前缀 ─► 光标定位末尾，从 typed_chars 续敲
        └─ 不匹配（原稿已改或线上被编辑） ─► 暂停交用户选择「清空重打 / 跳过」
  ──► 若无断点：
        在目标分卷点击「新建章节」─► 等待编辑器就绪 ─► 校验标题与正文皆为空

  ──► 标题逐字输入 + 回读校验
  ──► 正文逐字输入（段级回读纠偏 + 进度心跳 + 断点周期落盘）
        ├─ 收到「暂停」指令：当前字上屏后挂起，等待「继续」
        └─ 收到「停止并保存」指令：立即保存草稿 + 落盘断点 ─► 安全退出
  ──► 整章全文回读比对（100% 一致）

[3. 提交与核对]
  按模式执行：存草稿 / 立即发布 / 定时发布（排期复用 compute_schedule）
  ──► 防线 1：单章接口或状态迁移确认（拒绝仅凭弹窗消失判成功）
        └─ 若不可逆模式（立即/定时发布）确认失败：立即中止整批，绝不跳章！
  ──► 成功则清除该章断点，进入下一章

[4. 批末对账与收尾]
  调用 fetch_chapter_list 拉取目标卷真实章节/排期列表
  ──► 防线 2：核对本批记成功的每一章是否真实落地
  ──► 如有缺失：高亮告警 + 输出 compress_chapter_nums 可复用补传清单
  ──► 释放防休眠，断开驱动
```

### 4.2 断点续打存储（`.qidian_checkpoint.json`）

采用与现有状态文件相同的原子写机制（写 `.tmp` 后 `os.replace`，配合 `RENAME_RETRIES` / `RENAME_BACKOFF_S` 重试），单条断点记录字段如下：

- `book_id`：目标作品 ID
- `volume`：目标分卷名
- `file`：本地章节文件名（相对路径或文件名）
- `chapter_num`：章节号（可空）
- `title`：章节标题
- `draft_id`：平台/客户端草稿 ID
- `typed_chars`：已通过 DOM 回读确认无误的字符偏移量
- `text_sha256`：本地预处理后正文全文的 SHA-256 摘要（用于识别原稿是否在中断期间被修改）
- `driver_mode`：产生该断点的驱动模式（`electron` / `web`）
- `updated_at`：ISO 时间戳

**安全约束**：续打前若发现 `text_sha256` 变更，或编辑器回读文本不是当前本地正文的精确前缀，**严禁直接追加敲字**，必须提示用户决定「清空重打」还是「跳过该章」。

### 4.3 长耗时交互控制与防休眠

- **两级停止语义**：
  - **暂停 / 继续**：当前汉字上屏后即挂起打字循环，保持浏览器/客户端连接与断点，可随时恢复。
  - **停止并保存草稿**：发出取消信号后，打字机在当前字完成后立即退出循环，在 3～5 秒内触发草稿保存并更新 `.qidian_checkpoint.json`，避免用户因单章需 20～40 分钟而无法及时中断。
- **系统防休眠（`platforms/qidian/power.py`）**：
  - **macOS**：任务运行期间以子进程启动系统内置 `caffeinate -i -w <当前进程PID>`（阻止系统空闲休眠、保持网络连接不断，**允许显示器正常熄灭省电**；主进程即使异常退出，`-w` 绑定也会确保 `caffeinate` 自动退出释放）。
  - **Windows（预留）**：通过 `ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` 实现对等防休眠并在 `finally` 中恢复。

### 4.4 两道发布防线与失败中止策略

延续番茄引擎的核心原则，起点批量发布同样强制执行两道防线：

1. **单章提交确认**：
   - 通过网络响应监听（匹配发布/保存接口的成功返回码）**或**提交后页面跳转/草稿转为已发布或定时状态来判定成功，绝不以「确认按钮消失」当成功。
   - 若服务端返回字数不足、敏感词/合规审核拦截、频繁操作限流等提示，原样提取中文提示记入失败原因。
   - 重试前必须先检查该章是否已出现在草稿或章节列表中，防止网络超时重试建出重复章节。
2. **批末真实列表对账**：
   - 整批结束后重新拉取该作品/分卷下的真实章节与定时队列列表，将本批日志记为成功的章节逐一核对；任何章节在平台侧找不到均标红提示，并用 `compress_chapter_nums` 生成补传区间。
3. **不可逆模式失败即止**：
   - `publish`（立即发布）与 `schedule`（定时发布）一旦单章确认失败（经安全重试仍失败），**立即中止整批**并保存剩余未处理清单，绝不跳过失败章继续发后续章节造成章节顺序错位。

---

## 5. CLI、WebView 界面与配置持久化

### 5.1 CLI 子命令组

在 `fanqie_upload.py` 中新增 `qidian` 子命令组，与番茄现有子命令完全隔离，不改变任何现有参数与行为：

| 命令 | 用途 | 关键参数 |
| ---- | ---- | -------- |
| `qidian probe` | Gate-0 实机探测 | `--app-path`（可选自定义客户端路径） |
| `qidian login` | 打开客户端/网页登录并保存会话 | `--driver auto\|electron\|web`、`--account` |
| `qidian books` | 列出起点作品与分卷 | `--driver`、`--account` |
| `qidian upload <目录>` | 批量拟人逐字上传/发布 | `--book-id`、`--volume`、`--publish`、`--schedule DATE`、`--per-day N`、`--time HH:MM`、`--wpm-min`、`--wpm-max`、`--typo-rate`、`--chapters`、`--modified-after`、`--modified-before`、`--volume-files`、`--resume`、`--driver` |

### 5.2 配置与状态隔离

- **登录态隔离**：保存为 `.auth_qidian.json`（及命名账号 `.auth_qidian_<账号名>.json`），文件权限收紧为 `0600`，已被现有 `.gitignore` 的 `.auth_*.json` 规则覆盖，不会入库。
- **断点文件**：`.qidian_checkpoint.json` 存放于脚本同级目录，实施时同步加入 `.gitignore`。
- **配置持久化**：在 `config.json` 中新增独立的 `"qidian"` 子对象存放起点偏好（驱动模式、客户端路径、`wpm_min`、`wpm_max`、`typo_rate`、`prevent_sleep`、`ime_mode` 等），不改动既有番茄配置字段。

### 5.3 WebView 界面接入（`fanqie_web.py` + `web/`）

- **顶栏平台切换器**：在 `web/src/App.tsx` 顶栏新增「番茄作家 / 起点作家助手」切换器：
  - **共用区域**：本地目录选择、单章/按卷章节扫描预览表、修改日期与章节号筛选、排期预览、底部日志面板全部共用。
  - **起点专属交互区**：
    1. **客户端与驱动状态条**：显示当前驱动状态（`● 桌面端后台接管` / `● 网页版云同步兜底` / `○ 未探测`）与「检测客户端」按钮。
    2. **作品/分卷与模式面板**：选择起点作品与分卷，切换「存草稿 / 立即发布 / 定时发布」。
    3. **拟人打字设置面板**：默认「真人手速（60～150 字/分）」，支持调节速度区间、错字回删频率、防休眠开关；若存在 `.qidian_checkpoint.json` 断点，顶部展示续打提示条（「续打第 N 章（已完成 X/Y 字）」或「清空重打」）。
    4. **实时码字仪表盘（运行中显示）**：展示当前章节、已敲字数/总字数进度条、实时速度（字/分）、预计剩余时间（ETA），以及**「暂停 / 继续」**与**「停止并保存草稿」**控制按钮。
- **遵循仓库 Web 架构守卫**：
  - `web/bridge/api.py` 严守薄壳原则：只负责异步调度、事件队列与调用 `platforms.qidian.*` 并序列化返回值；**禁止**在 `api.py` 中出现起点 URL、选择器、打字循环或重试退避策略。
  - 实时码字进度通过现有 `EventBus` 推送 `kind="progress", scope="typing"` 事件，沿用现有 150ms 轮询通道，不引入额外的推送机制。
  - 前端所有起点中文文案均由 `platforms/qidian/vocab.py` 经 `get_state().vocab` 下发，TS 源码中不硬编码第二份文案；界面改动后必须执行 `cd web && npm run build` 同步更新 `web/dist`。

---

## 6. 仓库约定兼容与分阶段验证计划

### 6.1 仓库约定与守卫兼容性

- **Python 3.10 兼容**：全部新增代码禁止使用 PEP 701 同款引号嵌套 f-string、`except*` 等 Python 3.11/3.12+ 语法，确保 `tests/test_py310_compat.py` 与 `python -m compileall` 通过。
- **静态检查与既有守卫**：保持 `pyflakes` 零错误；保持 `test_no_duplicate_logic.py`、`test_web_bridge_thin.py`、`test_web_bridge_parity.py`、`test_entrypoint_parity.py`、`test_shared_wording.py` 全绿。
- **文档与产物同步**：正式实现完成后同步更新 `README.md` 与 `web/dist`。

### 6.2 分阶段实施路线

| 阶段 | 核心交付物 | 阶段退出条件（Gate） |
| ---- | ---------- | -------------------- |
| **Phase 0：实机探测** | `platforms/qidian/probe.py` + `qidian probe` | 在本机实测「作家助手」桌面端是否支持 `--remote-debugging-port`；收集并记录编辑器、选卷、发布弹窗与真实接口结构，正式敲定默认启用 `electron` 还是直接启用 `web` 驱动 |
| **Phase 1：打字机与韧性底座** | `human_typer.py`、`checkpoint.py`、`power.py`、`vocab.py` | 零依赖单元测试全部通过（四层时间分布、A/B/C 三类错字自愈 100% 还原、断点原子写与前缀校验、防休眠开关） |
| **Phase 2：驱动与发布编排** | `driver_base.py`、`selectors.py`、实测可用驱动（`driver_electron.py` / `driver_web.py`）、`runner.py` | Mock 驱动集成测试通过（段级回读纠偏、单章失败即止、批末对账告警、暂停与秒级保存退出），并在测试草稿箱完成单章实机验证 |
| **Phase 3：双入口集成与文档** | `fanqie_upload.py` (`qidian` 子命令)、`web/bridge/api.py`、`web/src/`、`web/dist`、`README.md` | CLI 冒烟、WebView 构建与 `web/dist` 同步、全仓 `tests/test_*.py`、`pyflakes` 全部通过 |

### 6.3 新增测试覆盖计划

- `tests/test_qidian_human_typer.py`：
  - 固定随机种子校验字符间隔呈非均匀右偏分布，换算速度稳定落在配置区间（默认 60～150 字/分）；
  - 校验句内/句末/段落/长思考停顿均正确触发；
  - 注入模拟 CDP 会话与模拟编辑器，验证 A/B/C 三类错字回删及无错字模式运行后，最终文本与原文 **100% 逐字一致**且全程无 `paste` 事件；
  - 验证标题录入关闭错字注入、暂停/恢复与取消保存信号响应及时。
- `tests/test_qidian_checkpoint.py`：
  - 校验断点原子写（复用 `RENAME_RETRIES`）、相同原稿精确前缀恢复、原稿变更或内容被人为改动时拒绝续打拼接。
- `tests/test_qidian_runner.py`：
  - 使用 Mock `QidianDriver` 验证：编辑器非空拒绝开敲、段级回读吞字自动局部补齐、连续纠偏失败熔断、单章发布确认失败立即中止整批不跳章、批末对账漏章精准报错、`SleepInhibitor` 正常进入与异常退出均正确释放。
- `tests/test_qidian_bridge_thin.py`（或扩展现有 Web 守卫）：
  - 校验 `web/bridge/api.py` 未引入起点 URL 字面量、起点选择器或打字循环；校验所有新增 Python 文件符合 Python 3.10 语法规范。
