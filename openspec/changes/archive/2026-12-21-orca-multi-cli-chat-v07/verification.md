# MemCanvas v0.7 验收记录

2026-12-21 · macOS arm64 · `orca-multi-cli-chat-v07` · C0–C3（1.1–4.4 全部完成）

验收对象为当前工作树（基于 v0.6 提交 `6238071`，包含 v0.6 OpenSpec 归档、Orca 对话架构调研报告与 v0.7 全部四阶段实现）。版本号沿用仓库 `0.3.0`，`v0.7` 指本次多 CLI 与 Orca 级对话工作台升级。未提交或推送 Git，未安装或替换 `/Applications/MemCanvas.app`，未触碰历史打包目录（`target/minimal-v05`、`target/arch-v06`）或个人工作区数据。全部自动化测试仅使用临时目录、历史库副本与离线脚本化 CLI 夹具，零付费模型调用。

**实施与审查分工**：
- **C0（1.1–1.4）与 C1（2.1–2.4）**：由 `Codex (gpt-6.3-astra / high)` 实施，主线程独立审查与复验通过。
- **C2（3.1–3.4）**：由 `Codex (gpt-6.3-astra / high)` 完成主体模块拆分与接线后触发额度上限；按用户明确授权（选项 2），由主线程 Antigravity 接管完成单 Agent 刷新合并修复、推理力度变更落库、分屏「停止」不抢焦修复、`composer.test.tsx` 单测与全量 E2E 验收。
- **C3（4.1–4.4）**：由主线程 Antigravity 独立完成实现、测试、全量回归、隔离 macOS 打包与本验收归档。

---

## 1. 交付范围与架构度量

### 1.1 四阶段交付摘要

| 阶段 | 任务 | 核心交付 |
|---|---|---|
| **C0** | 1.1–1.4 | `coding/catalog.py`（300s TTL 单飞缓存、非阻塞读取、强制刷新、精选回退与自定义模型保留）、`GET /api/coding-agents/catalog` & `POST /api/coding-agents/catalog/refresh`、`coding/dialects/claude_session.py`（双向 `stream-json` 控制协议审批/提问/插话/中断/上下文用量与发输入前安全单向回退）、`coding/dialects/gemini.py`（升格为第 6 个默认自动发现方言、`--acp --approval-mode default` + `NO_BROWSER=true` + OAuth 提示识别）、动态 `account_agents` 枚举与本机 `codex`/`claude` 零对话冒烟 |
| **C1** | 2.1–2.4 | `schema.py` 增量 5 可空列（v0.5 原库行哈希不变）、每 Bot 与并行子任务独立混编 `coding_agent`/`model`/`reasoning_effort`、跨 CLI 会话隔离、`runtime/turn_queue.py` + `routers/queue.py`（5 个队列端点、FIFO 自动续发、取消/失败自动暂停、立即发送/插话恢复、`session.queue.updated` 单调修订事件）与泛化 `steer` 接口 |
| **C2** | 3.1–3.4 | `apps/desktop/src/features/chat/composer/` 10 个模块化文件（`ComposerCard`、`ComposerToolbar`、`ComposerPrimaryButton`、`AgentModelPopover`、`PermissionPopover`、`ContextUsagePopover`、`ComposerAutocompleteMenu`、`sendState`、`usePickerFocusReturn`、`composer.css`），移除旧模态 `MinimalComposer`/`ReferencePicker`/`AgentModelPicker`，实现 320px/390px/720px `ResizeObserver` 优先级折叠、内联 `/` 与 `@` 补全、IME 组合安全与双击防误停 |
| **C3** | 4.1–4.4 | `TurnWorkingStatus.tsx`（`tabular-nums` 实时秒数、`已用时 / 已停止 / 失败` 折叠态与连续同名工具分组）、`JumpToLatestButton.tsx`（长对话上翻防抢滚与一键回底）、`ComposerTrayStack.tsx`（停靠式排队消息编辑/立即发送/插话/删除托盘）、`DockedPromptCard.tsx`（活跃会话审批/提问底部停靠 + 折叠单行条 + 解锁归还焦点）、`ThreadContextDrawer.tsx`（拆出后 `AgentsStage.tsx` 退出超限基线）、`AgentAccounts.tsx`（动态 Codex/Claude/Gemini 账户与目录刷新）、`BotDefaultsFields.tsx`（Bot 默认执行器/模型/推理力度）与全栈 `orca-chat.spec.ts` |

### 1.2 源码与架构棘轮度量

| 指标 | v0.6 基线 | v0.7 验收 | 变化 |
|---|---:|---:|---:|
| 产品 Python 物理行（`packages/**/*.py`，排除测试） | 33,230 | 34,641（156 文件） | +1,411 |
| 手写 TS / TSX 物理行（排除 `*.test.*` 与 `*.generated.*`） | 36,526 | 37,608（203 文件） | +1,082 |
| 生成类型文件 `schema.generated.ts` | 355 | 366 | +11 |
| `config/ratchets/max-lines.baseline` 超限豁免数 | 39 | **38** | **−1**（`AgentsStage.tsx` 退出基线） |
| `config/ratchets/frontend-boundaries.baseline` | 0 | **0** | 0 `CustomEvent` / 0 热 Map 整表订阅 |
| `check_package_boundaries.py` 违规数 | 0（151 文件） | **0（156 文件）** | 零研究依赖泄漏 |
| OpenAPI 契约规模 | 122 路径 / 138 操作 / 273 Schema | **127 路径 / 145 操作 / 281 Schema** | 零漂移 |

### 1.3 前端分包与懒加载审计（gzip 字节）

| 分包 / 静态闭包 | v0.6 | v0.7 | 说明 |
|---|---:|---:|---|
| HTML 入口静态闭包（`index-D8Ff_JsH.js` 链） | 294,361 | 302,118 | 未静态引入 4 个重型模块 |
| `BotHome` 静态闭包 | 382,223 | 390,491 | 未静态引入 4 个重型模块 |
| `BotHome` 单包 | 84,714 | 85,222 | +508 B |
| `TaskPlanWorkbench`（懒加载） | 19,939 | 19,940 | 保持按需动态加载 |
| `RepoPage`（懒加载） | 12,146 | 12,147 | 保持按需动态加载 |
| `vendor-flow`（懒加载） | 43,055 | 43,055 | 保持按需动态加载 |
| `vendor-elk`（懒加载） | 438,436 | 438,436 | 保持按需动态加载 |

---

## 2. 自动化回归与实机零对话冒烟

### 2.1 最终执行命令与结果

```sh
D=$(mktemp -d)
uv run --frozen --no-group research python scripts/export_openapi.py && node scripts/gen_openapi_types.mjs
uv run --frozen --no-group research pytest -m "not research" -ra
UV_PROJECT_ENVIRONMENT="$D/clean" uv run --frozen --no-group research pytest -m "not research" -ra
UV_PROJECT_ENVIRONMENT="$D/research-env" uv run --frozen --group research pytest -m research -ra
(cd apps/desktop && npm run build && npm test && npx playwright test --reporter=list)
python3 scripts/ratchets/run_all.py --prune
python3 scripts/ratchets/run_all.py --require-dist
openspec validate orca-multi-cli-chat-v07 --strict
git diff --check
```

| 验证项 | 结果 | 备注 |
|---|---|---|
| 产品后端与 MCP（`pytest -m "not research"`） | **373 passed**, 8 deselected（129.73s） | 含 `test_c0_multi_cli_catalog.py`（16）与 `test_c1_routing_and_queue.py`（18） |
| 独立干净无研究依赖环境 | **373 passed**, 8 deselected（133.63s） | 验证 `fastembed`/`numpy`/`sklearn`/`umap`/`memcanvas_eval` 均未安装且未加载 |
| 研究组（`pytest -m research`） | **102 passed**, 373 deselected（44.84s） | 隔离环境通过 |
| 前端 Vitest（`npm test`） | **44 文件，231 passed**（5.11s） | 含新增 `composer.test.tsx`（6）与 `c3StreamAndDock.test.tsx`（6） |
| 前端生产构建（`npm run build`） | **通过** | `tsc -b` + Vite 2,874 模块；保留既有 >500 kB 与混合导入提示 |
| 全量 Playwright E2E（`npx playwright test`） | **26/26 passed**（1.7m） | 含新增 `orca-chat.spec.ts`（2 项全链路场景，拆出 `codex_orca_modes.py` 后另单独复跑 2/2 通过） |
| 架构棘轮（`--prune` 与 `--require-dist`） | **均 5/5 通过** | 扫描 480 文件，38 豁免，0 错误 |
| `openspec validate orca-multi-cli-chat-v07 --strict` | **valid** | — |
| `git diff --check` | **通过** | 无空白/冲突标记 |

### 2.2 `orca-chat.spec.ts` 端到端覆盖点

1. **内联 Popover 与补全**：`Agent · 模型` 内联 Popover（0 模态 `<Dialog>`）、模型搜索、推理力度切换、`刷新目录`、焦点归还；`@` 文件与项目记忆节点分组补全、`/` 斜杠命令补全及键盘导航。
2. **停靠式交互与防抢滚**：活跃会话的工具审批与结构化提问停靠于底部输入区（`.mc-docked-card.desk-question`）、折叠为单行条查看历史后展开批准/作答、解锁后焦点归还底部输入框；长对话上翻展示 `JumpToLatestButton`（`回到底部`）并点击复位。
3. **运行中排队托盘与实时插话**：运行中连续入队 2 条消息（`ComposerTrayStack` 显示 `排队中 · 2`）、托盘内联编辑第 1 条、删除第 2 条、`Ctrl+Enter` 实时 Steer、主回合结束后 FIFO 自动续发、`TurnWorkingStatus` 展开分组工具轨迹；点击「停止」后验证 `已停止` 态与队列自动暂停（`队列已暂停 · 1`），点击「立即发送」恢复完成。
4. **混编多 CLI 与响应式零溢出**：新建带 `Claude Code / sonnet / high` 默认配置的 `ClaudeBot` 并执行真实双向 `stream-json` 回合；设置页动态展示 `Codex` / `Claude Code` / `Gemini CLI` 账户与目录刷新；并行协作同时派发 `Codex (gpt-5.4 / high)` + `Claude (claude-sonnet-4-6 / medium)` 到隔离工作树并均完成；1440×900、1024×680 以及折叠侧栏后的 **320px** 窄对话框（触发 `更多选项` 溢出菜单）在明暗双主题下均满足 **0 px 横向溢出**。

### 2.3 本机真实 CLI 零对话冒烟（C0 实测）

- `/opt/homebrew/bin/codex --version`：`codex-cli 0.177.4`，App Server `model/list` 实时返回 **12 个模型**（默认 `gpt-6.3-astra`，支持多档推理力度），REST 目录强制刷新 HTTP 200（`source=live`）。
- `/opt/homebrew/bin/claude --version`：`2.1.317 (Claude Code)`，`claude auth status --json` 返回 `loggedIn=true`（`oauth_token`），账户 REST 返回 `signed_in`。
- Gemini CLI：本机未安装，动态枚举探测返回 `not_installed`（离线 ACP 启动、审批、原生恢复与 OAuth 提示均由 `test_c0_multi_cli_catalog.py` 验证）。

---

## 3. 隔离 macOS 打包、验签与启动基准

构建与产物完全隔离于 `/Users/linkwind/Code/MemCanvas/apps/desktop/src-tauri/target/orca-chat-v07/release/bundle`，未修改 `src-tauri/` 源码或系统已安装应用。

| 产物 | 体积 | SHA-256 |
|---|---:|---|
| `macos/MemCanvas.app`（内容树摘要） | 51 MiB | `8c38813cc51ce3e2e97c40fb91ba20cf822d3c920f3904461820498f99bd4e31` |
| `dmg/MemCanvas_0.3.0_aarch64.dmg` | 27 MiB | `4f2dc78a9977d66a14e2a0732f4e4a924317cf904c95855c05c2455b1ffbee70` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-desktop` | — | `8e638b98a1f753f7cb605aa9330f08874f52d1f8e1a8c83cf7b19909a9535d57` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-sidecar` | — | `ac4b8eb09d2ce30c5240f0381f928541ce9f39ec739eef43991fddced07cfbfe` |

- **签名与镜像校验**：原 `.app` 与只读挂载 DMG 后 `ditto` 复制的 `.app` 均通过 `codesign --verify --deep --strict --verbose=2`（`valid on disk` / `satisfies its Designated Requirement`，ad hoc 本地签名，未做 Developer ID 签名与 Apple 公证）；`hdiutil verify` 返回 `VALID`；原包与镜像副本的内容树 SHA-256 与双二进制 `cmp` 逐字节全等。
- **内置引擎冷/热启动采样**（DMG 副本 `memcanvas-sidecar --sidecar --port 0 --host 127.0.0.1`，独立临时 `HOME` / `CFFIXED_USER_HOME` 与随机 Bearer Token，6 次全新进程）：

| 耗时（ms，自进程启动计时） | 首次冷启动 | 热 1 | 热 2 | 热 3 | 热 4 | 热 5 | 热启动中位数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `stdout ready` | **745.3** | 370.3 | 367.9 | 380.3 | 376.8 | 375.1 | **375.1** |
| 完成 `/api/health` + 授权 `/api/workspace` | **821.5** | 437.8 | 434.0 | 447.1 | 443.3 | 441.7 | **441.7** |

6/6 健康检查与授权工作区请求返回 HTTP 200（路径隔离于临时 `HOME`），关闭 stdin 后 6/6 以退出码 `0` 干净退出。
