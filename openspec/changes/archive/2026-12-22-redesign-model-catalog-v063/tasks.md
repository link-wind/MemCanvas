## 1. Phase 1：目录契约 v2 与执行链路真实性

- [x] 1.1 将 `coding/catalog.py` 转换为包 `coding/catalog/`（消除模块遮蔽，保留公开导入），在 `catalog/models.py` 定义新契约（`status` / `source` / `stale` / `catalog_epoch` / `revision` / `configured_model` / `configured_effort` / `EffortOption` / `is_legacy` / `resolved_model` / `detail`）、移除硬编码 `_FALLBACK` 假模型列表、建立 `efforts` 单向派生与弱→强排序/Claude 别名消歧/Codex 旧模型分类
- [x] 1.2 修复全链路模型与推理力度真实性：`DriverCapabilities.effort_transports` 改为复数能力，Codex `exec`（含 `resume`/非 Git/带图 `-i`）透传 `-c model_reasoning_effort=<effort>`，Claude 双向控制与单向 fallback 共享 `--effort` 构造，`codex_app_server.py` 区分 requested vs resolved effort，`launch.py` 与会话配置区分字段缺省与显式重置为默认
- [x] 1.3 修复前端默认模型隐式固化与 Bot 配置缺陷：`EffortPopover` 修改力度时保持原始 `model` 不锁定默认模型，`BotDefaultsFields` 改用共享模型解析、保留自定义输入焦点且不为未知自定义模型错误继承默认力度；同步导出 `openapi.json` 与 `schema.generated.ts`，补齐 Phase 1 离线单测（覆盖空目录发送、自定义模型、真实 CLI argv/RPC 校验）

## 2. Phase 2：安全隔离的多 CLI 零对话实时探针

- [x] 2.1 新建 `catalog/identity.py` 与 `catalog/probes/process.py`：实现专用最小白名单探针环境（剥离无关供应商 Key / `NODE_OPTIONS` / `PYTHONPATH` / `GIT_*`）、项目树外空临时 `cwd`、输出/帧大小上限、单一 stdout 读循环、进程组强制回收，以及统一账户分类（ChatGPT / API Key / `requiresOpenaiAuth: false` 自定义 Provider / `signed_out`）
- [x] 2.2 实现 `catalog/probes/{codex.py,claude.py,antigravity.py}`：Codex 使用 `-c project_root_markers=[] -c approval_policy=on-request -c features.plugins=false` 与 `account/read(refreshToken=false)` + `config/read` + 分页 `model/list` + `models_cache.json` 新鲜度降级判定；Claude 使用 `--strict-mcp-config --mcp-config '{"mcpServers":{}}' --no-session-persistence --setting-sources user` 三条 `control_request`（永不发用户消息、绝不降级）；Antigravity 解析 `agy models` 保留真实变体 ID；Gemini 保持 `initialize + NO_BROWSER=true` 且返回 `session_required`（禁止创建枚举会话）
- [x] 2.3 强制执行安全边界与隔离测试：禁止启动预热、GET、全量刷新与单 Agent 刷新自动执行工作区 `cli_override`、`dsh` 与 `custom`；迁移并扩展 `tests/test_c0_multi_cli_catalog.py` 与探针安全套件，验证隔离夹具下零用户消息、零 Gemini 会话、零越权自定义执行与超时清理

## 3. Phase 3：用户级 SQLite 持久化、版本守卫、受控预热与实时同步

- [x] 3.1 新建 `catalog/persistence.py`：实现用户私有 SQLite 缓存（`~/.memcanvas/model-catalog-v2.sqlite3`，支持 `MEMCANVAS_MODEL_CACHE_PATH` 覆盖、目录 `0700`/文件 `0600`、按目录身份行级事务、损坏隔离降级）与完整 `inputStamp`（覆盖可执行文件身份、Codex/Claude/Gemini 配置文件与认证文件身份、白名单 env 摘要及 Keychain 不可验证账户连续性降级保护，绝不落盘原始凭证/错误明文）
- [x] 3.2 完善 `catalog/service.py`、`routers/system.py` 与 `runtime/lifespan.py`：落地“账户级基础目录 + 项目级内存运行时观测”双层隔离、`generation / catalog_epoch / revision` 三元防覆盖守卫、单飞去重、`GET /catalog?wait_ms=` 总预算等待（客户端超时不取消共享探针）、仅针对最近使用且可信 Agent 的后台限流预热（`Semaphore(2)`），以及显式 `scope="workspace"` / `entity_id=agent_id` 的 WS `catalog.updated` 广播
- [x] 3.3 下沉共享 `apps/desktop/src/stores/useCatalogStore.ts`（绑定 `client + workspaceIdentity + projectId + connectionGeneration`、按 `agent_id` 细粒度订阅、兼容旧 `fallback` 转换），在 `runtimeSync.ts`（推进 `cursor` 不抬升 `globalRev`）与 `useWorkspaceRuntime.ts`（首次建连与 `sync.reset` 自动补水合）接入实时同步，将 Composer、`BotDefaultsFields`、`AgentAccounts` 全部统一至该 Store 并补齐并发/隔离/缓存回归测试

## 4. Phase 4：Orca Agent Rail 模型选择器与 Codex/Antigravity 思考力度 UI

- [x] 4.1 重构 `AgentModelPopover.tsx` 与触发器：实现紧凑触发器（`[AgentIcon] Model` / `Model · 默认` / `CLI 默认` 与完整 `aria-label`）、左侧 38px Agent 图标栏（浏览不保存，确认选择才持久化，搜索时高亮匹配 Agent）、去杂音纯模型列表（去掉 `精选`/`默认` 徽章、保留显式 Claude 别名并用 muted `detail` 消歧、折叠 `更多模型 (N) ›` 同时保持已选旧模型/自定义 ID 可见、诚实骨架屏/未登录/重试状态、当前 Agent 始终可一步输入自定义 ID）
- [x] 4.2 移除弹窗内 `<details> 高级选项`（底部仅留 `管理本机 Agent…`），在工具栏溢出/更多菜单中落地 **「会话运行设置…」**（`自动 / App Server / exec / ACP`、`自动 / 本机工作区 / 隔离工作树`、`恢复自动` 与下一回合生效提示），保持会话级覆盖工作流完整
- [x] 4.3 重构 `EffortPopover.tsx` 与 `composer.css`：实现 Codex/Antigravity 风格 4 格动态 `<EffortBars />` 图标（`currentColor`、`aria-hidden`）、友好中英文档位名称与 1 行语义描述、垂直 `menuitemradio` 菜单（`min(100%, 300px)`、滚动、键盘导航、`跟随 CLI`、重新打开自动滚入视图、关闭还焦点）、切换模型按兼容或回退默认处理不擅自升档，并守卫 `ComposerCard.tsx` 快捷键在无可用 effort 时不打开空面板

## 5. Phase 5：全量测试、双主题视觉复核、门禁与隔离打包验收

- [x] 5.1 升级离线 CLI E2E 夹具（`apps/desktop/e2e/fixtures/codex_cli.py` 支持组合 RPC 状态机）与受影响的 Vitest / Playwright 套件（`composer.test.tsx`、`ThreadComposer.test.tsx`、`c3StreamAndDock.test.tsx`、`ui-shell`、`codex-app-server`、`m2-coordination`、`orca-chat`、`p4-full-loop`、`composer-t3`），新增覆盖安全探针、并发竞态、项目隔离、Keychain/损坏缓存、空目录发送与 Agent Rail/Effort 交互的端到端测试
- [x] 5.2 实拍 1440×900 / 1024×680 / 320×680 明暗双主题截图（Agent Rail 模型选择器、折叠旧模型、未登录/重试态、Codex/Antigravity 思考力度垂直菜单、工具栏会话运行设置），逐屏目视验收对齐、对比度与 0 px 横向溢出
- [x] 5.3 运行全量 6/6 架构与 UI 棘轮（`--prune` 与 `--require-dist`）、产品/无研究隔离/研究组 pytest、Vitest、全量 Playwright E2E 与 `openspec validate redesign-model-catalog-v063 --strict`，在隔离目录 `apps/desktop/src-tauri/target/model-catalog-v063` 完成 macOS `.app`/`.dmg` 打包、验签、冷热启动采样并归档 `verification.md`
