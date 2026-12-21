## 1. C0：多 CLI 模型/力度目录与 Claude 双向会话 / Gemini ACP 适配

- [x] 1.1 新建 `packages/memcanvas-server/src/memcanvas_server/coding/catalog.py`（单飞缓存、按需刷新、精选回退与自定义模型保留）及 `GET /api/coding-agents/catalog`、`POST /api/coding-agents/catalog/refresh`，接入 Codex App Server `model/list` + `reasoningEffort`、Claude 列表与 Gemini/ACP 热更新，并同步导出 OpenAPI 与 `schema.generated.ts`
- [x] 1.2 新建 `packages/memcanvas-server/src/memcanvas_server/coding/dialects/claude_session.py` 并升级 `claude.py`，实现基于双向 `stream-json` 控制协议的工具审批、结构化提问、实时中断/插话与上下文用量解析，在旧版或受限环境下确定性降级至单向 `stream-json`
- [x] 1.3 升级 `packages/memcanvas-server/src/memcanvas_server/coding/dialects/gemini.py` 与 `adapters.py`，将 Gemini CLI 升格为默认自动发现的一等方言，采用 Orca 的 `--acp --approval-mode default` + `NO_BROWSER=true` 接入统一 ACP 传输（含审批、原生恢复与 OAuth 登录提示识别），并将账户探测列表改为按 `DriverCapabilities.account_probe` 动态枚举
- [x] 1.4 编写离线协议单测 `tests/test_c0_multi_cli_catalog.py`，覆盖 Codex/Claude/Gemini 目录缓存与降级、Claude 双向审批/提问/中断及单向回退、Gemini ACP 启停/审批/认证提示，并对本机已安装的 `codex`/`claude` 执行零 token 消耗的版本/探测冒烟核对

## 2. C1：按 Bot/子任务独立混编模型与会话级排队/插话引擎

- [x] 2.1 在 `packages/memcanvas-core/src/memcanvas/storage/schema.py` 的增量迁移中追加 `reasoning_effort`（`agent_sessions`、`coordination_plan_items`）及 Bot 默认配置列（`workbench_bots.default_agent`/`default_model`/`default_effort`），验证既有 v0.5/v0.6 数据库零损平滑升级
- [x] 2.2 全链路透传 `coding_agent`、`model` 与 `reasoning_effort` 至 `SessionRuntime`、各 CLI 方言、`bot_home` 与协作计划起草/派工，支持每个 Bot 与每个并行子任务独立混编 CLI/模型/力度，并支持会话内预约下一回合切换而不丢历史与草稿
- [x] 2.3 新建 `packages/memcanvas-server/src/memcanvas_server/runtime/turn_queue.py` 与队列 REST 端点（`GET/POST/PATCH/DELETE/send-now`），接入 `RevisionClock` 事件流（`session.queue.updated`）、回合完成后 FIFO 自动续发、停止/失败自动暂停队列，并将 `/api/agent/runs/{run_id}/steer` 泛化为遵循 `DriverCapabilities.steering` 的统一插话接口
- [x] 2.4 同步更新 OpenAPI 与前端契约，编写 `tests/test_c1_routing_and_queue.py` 验证混编 CLI 并行任务执行、会话内无损切换、队列编辑/删除/插队/自动续发/停止暂停与统一 Steer/降级行为

## 3. C2：Orca 级底部对话框、内联 Popover 选项栏与响应式工具栏

- [x] 3.1 在 `apps/desktop/src/features/chat/composer/` 下拆分实现 Orca 风格底部对话框核心：`ComposerCard.tsx`、`ComposerToolbar.tsx`（`ResizeObserver` 优先级折叠 + `...` 溢出菜单，适配 320px/390px/720px）、`ComposerPrimaryButton.tsx`（Send / Stop / Steer / Queue 切换、双击防误停、`onMouseDown` 保焦点）与 `sendState.ts`
- [x] 3.2 实现全内联顶置 Popover 控件并移除原模态 `<Dialog>`：`AgentModelPopover.tsx`（Agent 分组标签、可搜索模型列表、推理力度选择、自定义模型、目录刷新与折叠的高级工作树/协议选项）、`PermissionPopover.tsx`（带当前 Agent 语义说明的只读/询问/自动菜单，运行中支持预约下回合切换）与 `ContextUsagePopover.tsx`（悬停/点击明细拆解、不抢焦点）
- [x] 3.3 实现紧贴输入框正上方的内联浮动补全菜单 `ComposerAutocompleteMenu.tsx`（`/` 斜杠命令与 `@` 项目文件/记忆节点分组补全，支持 `↑`/`↓`/`Tab`/`Enter`/`Esc` 键盘导航），补齐 IME 组合安全提交与选后焦点归还 hook `usePickerFocusReturn.ts`
- [x] 3.4 将新对话框接入 `ThreadComposer.tsx` 与 `ChatHost.tsx`，编写 `apps/desktop/src/features/chat/composer/composer.test.tsx` 验证零模态弹窗、320px/390px 优先级折叠、IME 回车防误发、双击防误停与 `Cmd/Ctrl` Steer/Queue 预览

## 4. C3：对话流打磨、停靠式交互卡、排队托盘与全量验收

- [x] 4.1 实现 `TurnWorkingStatus.tsx`（`tabular-nums` 实时计时状态行与完成后点击展开/收起思考及分组工具轨迹）与 `JumpToLatestButton.tsx`（长对话上翻防抢滚与一键回底跟随），接入 `Timeline.tsx` 与 `AgentsStage.tsx`
- [x] 4.2 实现统一 `ComposerTrayStack.tsx`（对话框上沿停靠的排队消息编辑/立即发送/删除卡片与活动工作者条）与 `DockedPromptCard.tsx`（当前会话的工具审批与结构化提问直接停靠在底部输入区，支持折叠为单行 Strip 回看正文并在提交后归还焦点）
- [x] 4.3 更新设置页「本机 Agent」与 Bot 配置入口，支持动态展示多 CLI（Codex / Claude / Gemini）账户与目录刷新，以及为每个 Bot 配置默认执行器、模型与推理力度
- [x] 4.4 执行全量架构棘轮（`run_all.py --prune` 与 `--require-dist` 5/5 全绿，0 `CustomEvent`，0 热 Map 订阅，OpenAPI 零漂移，四大懒加载分包 intact）、产品/干净环境/研究组 pytest、Vitest、全量 Playwright E2E（新增 `apps/desktop/e2e/orca-chat.spec.ts` 覆盖内联模型/力度选择、内联 `@`/`/` 补全、运行中排队与插话、停靠式审批/提问、回到底部、混编多 CLI 协作及 320px/1024px/1440px 明暗零溢出）、`openspec validate orca-multi-cli-chat-v07 --strict`，并在隔离目录 `apps/desktop/src-tauri/target/orca-chat-v07` 完成 macOS 打包、验签与 `verification.md` 归档
