## Why

MemCanvas v0.65 已具备本地多 CLI 编排、岗位化 Bot 与自动项目记忆，但在多账号切换（尤其是 Codex 与 Antigravity 账号轮换与配额管理）、跨 CLI 模型上下文交接以及高频长对话体验上，与 T3 Code 仍存在显著代差：当前跨 CLI 切回原驱动（`A → B → A`）会错误复用过期外部会话导致中间回合失忆，切换模型会直接切碎上下文且缺少省略项按需回读能力，回滚仅支持纯对话而无法原子还原代码工作树改动，流式渲染全量重排、阅读定位与输入防打断体验也尚未达到 60fps 桌面端工程级水准。

本次 `v0.66`（`t3-experience-v066`）在严格保持 MemCanvas 轻量（Tauri v2 + Python/FastAPI + SQLite，无 Electron 膨胀）与全部架构棘轮的前提下，系统吸收 T3 Code 的核心架构与对话人体工学设计，全面升级多账号管理、确定性跨 CLI 零 LLM 上下文交接、隐藏 Git 引用原子回滚以及 60fps 流式与零打断对话体验。

## What Changes

- **多账号实例体系与协议加固（Phase 1）**：
  - 引入 `ProviderInstanceId`（默认实例 ID 与驱动 ID 一致以保持零迁移兼容），支持同一 CLI 下配置并一键切换多个账号实例。
  - **Codex**：基于 Shadow `CODEX_HOME`（共享 `sessions`/`sqlite`/`skills`/`worktrees`/`logs` + `CODEX_SQLITE_HOME`，隔离私有 `auth.json`/`models_cache*.json`）与共享 `continuation_key`，实现对话中途热切账号并原生 `thread/resume` 续接。
  - **Antigravity (`agy`)**：每账号独立 SHA-256 哈希 `0o700` 目录、`--gemini-dir`、`--app-data-dir antigravity-acp`、`AGY_ACP_FORCE_FILE_STORAGE=1`、`AGY_CLI_FORCE_FILE_TOKEN_STORAGE=1`、`SSH_CONNECTION` 防浏览器抢弹、`BROWSER` OAuth 回调捕获钩子及 `agy usage` 配额探测。
  - **Claude Code**：每账号独立 `CLAUDE_CONFIG_DIR`（在 macOS 上严禁覆写 `HOME`），并剥离嵌套会话环境变量。
  - **协议加固**：Codex `auto`/`full-access` 补齐精细 `approvalPolicy` 与 `turn/start` 显式 `collaborationMode`；Antigravity ACP 声明 `fs: {readTextFile: true, writeTextFile: false}` 并实现受限于工作区的只读 `fs/read_text_file` 处理器，同时支持 `geminiPromptUsage` 上下文用量记账。
  - 升级设置页 `AgentAccounts` 与输入框切换器支持多账号增删、登录、配额刷新与按账号切换。
- **确定性零 LLM 跨 CLI 上下文交接与 `memcanvas_thread_read`（Phase 2）**：
  - 修复 `A → B → A` 外部线程映射失忆缺陷：为 `external_session` 引入结构化版本记录（`thread_id`、`last_seen_run_id`、`last_seen_rowid`、`retired_by_compaction`，完全兼容既有字符串值），仅在当前 CLI 无中间其他驱动/压缩断层时复用原生续接。
  - 升级 `session_history.py` 为确定性零 LLM 上下文交接引擎：动态窗口预算（上限 16k tokens / 64 KiB，按图像 8,192 / 文件 4,096 扣减）+ 7 级优先级打包（最新用户指令 → 最新回复 → 首条用户指令 → 最新命令/文件结果含 2 KiB 尾部截断输出 → 最新 `file_change` 路径 → 其余回合新到旧 → 其余工具）+ 针对 `agy` 的 `/\u2060` 斜杠转义 + 两阶段交接（`pending → injected|inline`，Codex 优先原生 `thread/inject_items` 并 `-32601` 自动降级，Claude 追踪 `inline_context_length`）+ 未完成/失败附件自动结转 + 上下文溢出自动重建原生线程交接。
  - 在 `memcanvas-mcp`（同时暴露于 `full` 与 `slim` profile）新增 `memcanvas_thread_read(session_id, item_id, text_offset, max_chars)`，采用 UTF-16 代理对安全切片与 30 KiB 单次上限，供交接后的目标 CLI 按需回读省略项。
  - 前端新增切换外源 CLI 时的 `<HandoffRow pending />` 预告（不杀死当前活跃会话）、已提交系统交接分割线、同 CLI 模型/力度切换轻提示以及 `/clear` 武装待确认横幅。
- **隐藏 Git 引用回合检查点与原子文件+对话回滚（Phase 3）**：
  - 每回合执行前后通过临时 `GIT_INDEX_FILE` + `git add -A` + `write-tree` + `commit-tree -p HEAD` + `update-ref` 在 `refs/memcanvas/checkpoints/<scope>/ordinal/<n>` 写入隐藏快照，全程附带硬化 Git 参数（`safe.bareRepository=explicit`、`gc.auto=0`、`maintenance.auto=false`、`core.fsmonitor=false`、`GIT_CEILING_DIRECTORIES`）。
  - 升级 `worktree.py` 清理流程为原子同级 `.removing-*` 暂存删除（最后移动 `.git`），避免中途崩溃残留损坏注册。
  - 实现遵守 3 条安全不变量的原子回滚：隔离工作树保护检查、先验证并回退会话记录再动磁盘、写盘前强制备份 `pre-rewind` 隐藏引用与 `.git/index` 并在异常时自动恢复。
  - 升级 `Message.tsx` 回滚交互为双模式确认弹窗：区分「同时还原文件改动」（仅在具备合法检查点且受隔离保护时启用）与「仅回退对话保留文件」，并将原提示词与附件无损放回输入框。
- **60fps 流式渲染隔离、分块 Markdown 与冷静工作日志（Phase 4）**：
  - 将流式增量文本与思考文本从 `runsById` 拆离至独立按 `runId` 订阅的轻量流式 Store，确保每收到一个 token 仅当前活跃流式气泡重渲染；评估并干净接入 React Compiler（保证与 Vite 6 / React 19 / Vitest 零回归）。
  - 升级 `MarkdownView.tsx`：按块拆分流式 Markdown（流结束后保持分块结构以防文本选区与折行状态重置）、`@starting-style` 600ms 一次性块淡入、按需动态懒加载的轻量语法高亮（保持首屏 gzip 与 4 大懒加载分包棘轮全绿）、每代码块折行开关、双击行内 `code` 精准选中与可选 Mermaid 渲染。
  - 新增零重渲染 DOM 直写计时器（`tickTextContent`）、`IntersectionObserver` 离屏暂停脉冲动画、协议真实启动阶段文案、已完成回合自动折叠摘要（`已用时 Xs >`）以及全局单例 `SharedTooltipProvider`。
- **阅读人体工学、鱼眼小地图、`Cmd+F` 原生高亮搜索与零打断输入（Phase 5）**：
  - 发送消息时启用新回合顶对齐锚定（`anchoredEndSpace`）并在流式/交互活动后平滑释放；升级防抢滚为 40px 滞回跟随与 150ms 防抖「回到底部」胶囊。
  - 升级 `MessageRail.tsx` 为零重渲染双层 DOM 鱼眼进度小地图（`dataset.inView`、不拦截文字框选）。
  - 基于浏览器原生 `CSS.highlights` API 实现线程内 `Cmd+F` 搜索（视口分区高亮、`beforematch` 自动展开折叠块、零 DOM 包装污染）。
  - 长用户气泡自动渐变折叠（`mask-image`，`≥22rem → 11rem` 可一键展开）与媒体优先 1px 内描边；输入防打断套件（1500ms 打字守卫延后弹出新审批/提问、审批卡直接打字拒绝附言、500ms 停止按钮防误触守卫、提问卡 `1-9`/`Opt+1-9` 快捷键与 200ms 自动推进及被覆盖自定义答案回退至主草稿+撤销、行内虚线排队气泡并在主 TipTap `PromptEditor` 原地编辑、全局 Type-to-Focus + 分会话缓存 TipTap `EditorState` + 15s 空闲常亮光标 + Prompt Stash 草稿暂存 + 粘贴 API Key 密钥警示守卫）。

## Capabilities

### New Capabilities
- `provider-accounts-and-context-handoff`: 多账号提供商实例隔离与热切（Codex Shadow `CODEX_HOME`、Antigravity 文件存储与 OAuth 捕获、Claude `CLAUDE_CONFIG_DIR`）、确定性零 LLM 跨 CLI 上下文交接引擎（修复 `A → B → A` 断层、动态预算与 7 级打包、两阶段投递与溢出自动交接）以及 `memcanvas_thread_read` 分页历史回读工具。
- `git-turn-checkpoints`: 隐藏引用（`refs/memcanvas/checkpoints/...`）回合代码检查点、硬化 Git 子进程与原子工作树清理，以及遵守 3 条安全不变量的原子文件+对话回滚和确认弹窗。

### Modified Capabilities
- `multi-cli-runtime-and-catalog`: 补齐 Codex App Server 精细权限策略与 `collaborationMode`、Antigravity ACP 只读文件读取能力及 `geminiPromptUsage` 上下文用量解析，并支持按 `ProviderInstanceId` 隔离探测目录与账户配额。
- `conversational-turn-stream-and-dock`: 引入 60fps 流式文本隔离、分块持久 Markdown 与懒加载增量代码高亮、零重渲染 DOM 计时与离屏动画暂停、已完成回合自动折叠、发送顶对齐锚定、鱼眼进度小地图、`CSS.highlights` 线程内搜索与长用户气泡渐变折叠。
- `orca-composer-and-turn-queue`: 增加 1500ms 打字防打断守卫、审批打字拒绝附言、500ms 停止误触保护、提问数字快捷键与答案防丢恢复、行内虚线排队气泡主编辑器改写、全局 Type-to-Focus、分会话缓存 `EditorState`、Prompt Stash、粘贴密钥守卫、外源切换待交接预告与 `/clear` 武装横幅。
- `host-mcp-delivery`: 在 `memcanvas-mcp` 的 `full` 与 `slim` 两个 profile 中统一暴露 `memcanvas_thread_read`，使任意受托管 CLI 在跨 CLI 上下文交接后可直接分页回读被省略的历史回合与工具输出。

## Impact

- **后端 (`packages/memcanvas-core`, `packages/memcanvas-server`, `packages/memcanvas-mcp`)**：
  - 新增提供商实例存储与环境隔离模块、确定性上下文交接打包器、Git 隐藏引用检查点服务，升级 `launch.py`、`execution.py`、`session_history.py`、`worktree.py`、`codex_app_server.py`、`acp.py`、`context_usage.py` 与 `memcanvas_mcp/server.py`。
  - 严守既有 6 域路由结构（新接口挂靠 `routers/system.py` 与 `routers/sessions.py` 子路由），同步更新 `openapi.json` 与 `schema.generated.ts`。
- **桌面端 (`apps/desktop`)**：
  - 新增独立流式文本 Store、增量高亮懒加载分块（确保 `index` 入口与 4 大重包懒加载棘轮持续通过）、`CSS.highlights` 搜索与鱼眼小地图组件，升级 `AgentAccounts`、`MarkdownView`、`TimelineViewport`、`Message`、`MessageRail`、`PromptEditor`、`ThreadComposer` 及停靠审批/提问卡片。
  - 所有新增样式严格复用既有 6 个白名单 CSS 文件与语义 Token，严禁新增 CSS 文件或 raw `#hex`。
- **测试与发布**：
  - 扩展后端单元测试、Vitest 与 Playwright 双主题（`1440×900` / `1024×680` / `320×680`）视觉 E2E；全量验证 6/6 架构棘轮与三组 pytest，并在隔离目录 `apps/desktop/src-tauri/target/t3-experience-v066` 构建并验签 macOS `.app`/`.dmg`。
