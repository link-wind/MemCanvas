## 1. Phase 1：岗位化项目 Bot（模板 / SOUL / 技能绑定）与对话内建 Bot 提议卡

- [x] 1.1 在 `packages/memcanvas-core/src/memcanvas/storage/schema.py` 通过纯增量 `AGENT_COLUMN_MIGRATIONS` 扩展 `workbench_bots`（`template_key`、`soul_markdown`、`safety_boundaries_json`、`default_skills_json`、`look_around_focus`、`look_around_enabled`），新增 `coding/bot_templates.py`（4 类内置本地编码角色模板：协调者、缺陷排查专家、代码审查官、重构与测试专员），并扩展 `bot_home.py` 与 OpenAPI/TS 契约支持读写模板、SOUL、安全边界与默认 Skills
- [x] 1.2 在 `coding/packet.py` 与 `runtime/launch.py` 编译归属 Bot 的 `SOUL`、安全边界与只读验证后的默认 Skills 段落（同时保证项目内所有 Bot 共享同一项目记忆与代码漂移图谱），并在 `coding/output.py` / `bot_home.py` 增加结构化 `memcanvas-bot-offer` 提议解析与敏感信息过滤
- [x] 1.3 升级前端 `DeskDialog.tsx` / `BotDefaultsFields.tsx`（角色模板一键预填、SOUL/安全边界编辑与默认 Skills 选择）并新增 `BotOfferCard.tsx`（对话内一键「创建并切换」/「忽略」，未经用户点击绝不自动创建 Bot），补齐 Phase 1 后端单测、Vitest 与 Playwright E2E

## 2. Phase 2：代码漂移驱动的本地只读 `Look Around` 巡检与静默建议箱

- [x] 2.1 在 `schema.py` 增量建表 `bot_suggestions`，实现 `coding/look_around.py`（Layer 1 零 LLM 确定性本地传感器：代码引用漂移 `analyze_canvas_drift`、未合入已验证工作树、停滞工作项、待打捞决策；Layer 2 可选只读 CLI 巡检：强制 `permission_mode="read-only"`、受限只读命令白名单、禁止改文件与 `MEMORY.md`、60s 超时与 `[[QUIET]]` 静默标记）及对 `open`/`started`/`dismissed` 历史的强去重（每 Bot 最多 3 条 `open` 建议）
- [x] 2.2 新增 `routers/look_around.py`（`GET /api/canvases/{cid}/bots/{bid}/suggestions`、`POST .../look-around`、`POST .../suggestions/{sid}/action`）并同步 OpenAPI/TS 契约，支持 `start`（标记已启动并返回执行提示词或跳转引用）与 `dismiss`（永久防重复建议）
- [x] 2.3 新增前端紧凑静默建议箱 `SuggestionsCard.tsx`（仅在有 `open` 建议时渲染、无建议零占位、支持一键手动触发快速/深度巡检、一键「开始处理」驱动会话草稿/跳转与一键「忽略」），补齐 Phase 2 后端单测、Vitest 与 E2E

## 3. Phase 3：项目记忆高级治理（哈希锚点 Ops 整理 · 零 LLM 决策打捞 · Ride-Along 顺风车）

- [x] 3.1 在 `schema.py` 增量建表 `memory_tidy_runs`、`memory_salvage_state` 与 `session_ride_along`；实现 `coding/memory_ops.py`（`L<n>#<4-char-sha256>` 快照锚点、`merge`/`retire`/`demote` 逐条校验、≤ 25% 损耗上限、置顶/人工决策/用户决策语句/密钥条目铁律保护、确定性整理候选生成与事务化可撤销应用）
- [x] 3.2 实现零 LLM 决策打捞 `coding/memory_salvage.py`（中英文用户决策语态扫描归档记忆与历史回合、与较新活跃记忆/回合做关键词重叠 ≥ 0.50 与反转词交叉比对附注「可能已被后续结论替代」、单批最多 20 条、记录恢复/忽略状态）与 `coding/ride_along.py`（记忆变更/代码漂移/专职交接产出有界增量队列，在 `runtime/launch.py` 仅对原生续接会话的下一条普通消息一次性顺风车投递、严格跳过 `/` 斜杠命令并保留队列）
- [x] 3.3 扩展 `routers/memory_items.py` 暴露整理预览/应用/撤销与决策打捞扫描/恢复/忽略端点（同步 OpenAPI/TS），升级 `ProjectMemoryListView.tsx`（增加「整理项目记忆」预览/应用/一键撤销抽屉与「决策打捞」抽屉）并在对话回合元信息展示默认收起的被动 Ride-Along 同步标签，补齐 Phase 3 全套测试

## 4. Phase 4：统一宿主机 MCP 注入（`memcanvas-mcp` 自动投递 + `ownNames` 优先）

- [x] 4.1 实现 `coding/own_mcp_config.py`（基于 stdlib `tomllib`/`json` 只读解析 Codex/Claude/Gemini/Antigravity 用户级与项目级自有 MCP 配置名集合）与 `coding/host_mcp.py`（本地 `0600` 宿主机 MCP 注册表、默认自动启用的当前项目作用域 `memcanvas` 条目含 frozen sidecar `--mcp` 入口解析、凭据脱敏读取与 `ownNames` 冲突让位及诊断状态）
- [x] 4.2 将经 `ownNames` 过滤后的宿主机 MCP 注入接入 Codex（App Server `config` / `exec` 配置覆盖）、Claude Code（`0600` 临时 `--mcp-config` 并在进程退出自动清理，同时保证零对话探针与 planner 继续 `--strict-mcp-config` 纯净隔离）与 ACP（`agy`/`gemini` `session/new` & `session/load` `mcpServers` 字段），并在 `RunManager` 追踪每会话 `delivered_host_mcp_servers` 以便修改/删除宿主机 MCP 时仅通知实际接收过该服务的会话
- [x] 4.3 新增宿主机 MCP REST 路由与设置页 `HostMcpSettingsCard.tsx`（在既有 `SettingsPanes.tsx` 卡片化体系下管理 `memcanvas` 开关与自定义 stdio/HTTP MCP 服务、显示 `ownNames` 让位诊断、零密钥明文回传），补齐 Phase 4 单测、真实/桩 CLI 注入测试与 E2E

## 5. Phase 5：统一 5 态工作事项、静默工作者回传、前台自动已读与全量验证打包

- [x] 5.1 实现后端 `orchestration/work_items.py` 与前端 `features/bots/workItems.ts`（零破坏兼容既有任务/会话/计划表，统一投影 `working`/`waiting`/`needs_you`/`done`/`canceled` 5 态；为 `progress`/`heartbeat`/`agent_qa`/`memory_context` 标注 `coordinator_only` 静默可见性），并升级 `ResourcePanel.tsx` 与 `WorkspaceRail.tsx` 以「等你处理（Needs You）」+ 5 态事项收口呈现
- [x] 5.2 实现 `stores/useAttentionStore.ts` 前台可见自动已读策略（当前聚焦可见的 Bot/会话完成回合自动已读不闪红点；后台完成后安静标记、切入即消；真实 `needs_you` 审批/提问持续保留直至解决），补齐 Phase 5 单测与 E2E
- [x] 5.3 执行全场景 `1440×900` / `1024×680` / `320×680` 明暗双主题目视验收（Bot 模板/SOUL/Offer Card、Suggestions 建议箱、记忆整理撤销与决策打捞、Host MCP 设置与 `ownNames` 状态、5 态工作事项与无红点噪音）、运行全量回归矩阵（6/6 棘轮 `--prune --require-dist`、产品/无研究隔离/研究组 pytest、Vitest、Playwright、`openspec validate --strict`）并在隔离目录 `apps/desktop/src-tauri/target/role-bots-v065` 完成 macOS `.app`/`.dmg` 打包、验签、启动基准与 `verification.md` 归档
