## 1. R0：架构棘轮门禁与研究层剥离

- [x] 1.1 新建 `scripts/ratchets/check_max_lines.py`（预算 `.py`/`.ts` ≤ 350 行、`.tsx` ≤ 400 行、测试 ≤ 800 行，支持 `--prune` 单向收缩）与只减不增基线 `config/ratchets/max-lines.baseline`，并补齐棘轮单测证明新增超限或绕过必然失败
- [x] 1.2 新建 `scripts/ratchets/check_frontend_boundaries.mjs` 与包边界检查（冻结现存 `CustomEvent` 跨组件事件与高频全 Map 订阅基线、复用 `check-chat-bundle.mjs` 守住四大懒加载分包、禁止 `memcanvas-core` 导入研究依赖组或 `memcanvas-server`），并接入统一 `scripts/ratchets/run_all.py`
- [x] 1.3 将 `packages/memcanvas-core/src/memcanvas/backends/` 中 7 个论文对比后端（`amem`/`dense_rag`/`filesystem`/`flat_graph`/`long_context`/`raptor`/`retrieval`）迁出至独立可选目录 `research/memcanvas-eval/`，验证无 `--group research` 环境下 `memcanvas-core`、`memcanvas-server` 与 `memcanvas-mcp` 干净导入和运行
- [x] 1.4 梳理现有前后端测试清单，将研究对比测试与产品核心测试显式分层，确认核心不变量测试与 Golden E2E 基线全绿通过

## 2. R1：退役旧自带 LLM Runtime 与旧画布计划写入路径

- [x] 2.1 在 `packages/memcanvas-server/src/memcanvas_server/coding/` 实现轻量 `ScriptedDialect` 测试驱动（直接接入统一 CLI 执行路径），并将 `composition.py` / `composition_validator.py` 对 `ProviderGateway` 的可选引用解耦为最小可调用协议
- [x] 2.2 彻底退役旧自带 Python LLM Runtime（`runtime/llm.py`、`gateway.py`、`async_runtime.py`、`agent_runtime.py`、`runtime/toolsets.py` 与 `memcanvas_server/toolsets.py`，仅将 `sanitize_artifact_filename` 移入 `artifacts` 工具模块）及 `app.py` 中 `/api/providers*`、`/api/models` 路由，清除双轨 `builtin` 分支
- [x] 2.3 退役旧画布绑定计划的写入与派发入口（`POST /api/canvases/{cid}/plans`、`start/pause/cancel/verify/retry`）并移除前端 `apps/desktop/src/features/plans/`、`usePlanStore.ts` 与 `App.tsx` 挂载；保留 SQLite `orchestration_plans` / `plan_node_runs` 表与只读 `GET /api/plans/{plan_id}` 历史归档查看
- [x] 2.4 将保留的产品后端测试迁移至 `ScriptedDialect`，移除已废弃云网关与旧计划创建的死测试，验证历史工作区副本打开时旧计划只读可读、历史行零改写，并运行 `run_all.py --prune` 收缩基线

## 3. R2：拆解后端巨石与统一本机 CLI 方言层

- [x] 3.1 将 `packages/memcanvas-server/src/memcanvas_server/app.py`（2,325 行 / 120 路由）拆分为 `routers/` 下 6 个单一职责领域 Router（`projects.py`、`memory.py`、`sessions.py`、`orchestration.py`、`git.py`、`system.py`），`app.py` 收敛至 <150 行纯装配与中间件入口
- [x] 3.2 建立 `packages/memcanvas-server/src/memcanvas_server/coding/driver.py`（统一 `AgentDriver` 接口与 `DriverCapabilities` 能力矩阵）及独立极薄方言模块 `coding/dialects/{codex,claude,gemini,acp}.py`，实现能力缺失时的确定性降级（如原生恢复回退为 `hydrated_replay`）
- [x] 3.3 将 `run_manager.py`（1,222 行）拆分为无状态接入层、独立 `runtime/session_runtime.py`（子进程句柄、仓库锁、交互队列、回合差异基线）与 `runtime/endpoint.py`（遵循私有临时端点 `link` → 真实探活 → 单次 `rename` 的原子端点所有权协议及单测）
- [x] 3.4 拆分后端其余高耦合模块（`sqlite_store.py` 按领域拆出仓储子模块、`repo_sync.py` 抽离漂移校验与目录扫描），编写「注册模拟新 CLI 方言零改动编排器与前端」验证测试，并执行棘轮基线收缩

## 4. R3：OpenAPI 自动契约、`RevisionClock` 统一事件流与前端 Keyed Store

- [x] 4.1 新建 `scripts/export_openapi.py` 导出权威 `openapi.json`，在桌面端接入 `openapi-typescript`（`devDependencies`）自动生成 `apps/desktop/src/api/schema.generated.ts` 与契约漂移检查脚本，重构 `apps/desktop/src/api/client.ts` 与 `types.ts` 收敛至 <350 行薄封装
- [x] 4.2 实现后端 `runtime/event_bus.py`（单调 `RevisionClock` + 单监听器扇出 + 带 `rev` 的统一 WebSocket 事件信封），支持断线按 `since_rev` 增量补齐或单次版本化对齐
- [x] 4.3 在前端实现 `apps/desktop/src/stores/keyed.ts`（按实体 ID 精准订阅 `useEntityEntry` 与不可变局部更新）与统一 `runtimeSync` 模块，丢弃过期旧快照并彻底清除全部 16 处 `mc:bot-updated` / `mc:task-updated` `CustomEvent`；补充渲染次数单测证明高频流式输出时无关行 0 次重渲染
- [x] 4.4 按 400 行棘轮逐步拆分前端现存超大组件（`CanvasBoard.tsx`、`useCanvasStore.ts`、`NodeInspectorTab.tsx`、`ApprovalReviewCard.tsx`、`TaskPlanWorkbench.tsx` 内部子模块），运行 `check_frontend_boundaries.mjs --prune` 与 `check_max_lines.py --prune` 确认自定义事件基线归零

## 5. R4：`Project` 一等公民升级、MCP 对齐与全量架构验收

- [x] 5.1 在 `packages/memcanvas-core/src/memcanvas/storage/schema.py` 新增 `projects` 表并为 `canvases`、`workbench_bots`、`agent_sessions`、`coordination_tasks`、`execution_checkouts` 追加可空 `project_id` 列，实现打开 v0.5 及更早数据库时的单事务零损自动迁移与回填（附逐行哈希不变回归测试）
- [x] 5.2 实现 `Project` 一等公民 API（`/api/projects/{project_id}/*`，同时保留 `/api/canvases/{canvas_id}/*` 兼容别名）与桌面端多项目切换，使普通本地文件夹与 Git 仓库均无需先建画布即可直接开聊、协作与沉淀记忆，并确保项目间草稿、会话与记忆严格隔离
- [x] 5.3 更新 `packages/memcanvas-mcp/` 全部工具支持可选 `project_id` 寻址（同时 100% 向后兼容既有 `canvas_id`），验证外部 MCP 与桌面端共享同一活跃记忆视图、版本快照与来源过滤规则
- [x] 5.4 运行全量架构棘轮检查（代码瘦身统计、基线收缩对比、OpenAPI 契约同步、四大懒加载分包）、后端 + MCP pytest、前端 Vitest 与核心 Golden Playwright E2E（含普通文件夹直聊、多项目切换、双 Agent 协作闭环与 v0.5 老库零损升级），并在独立目录完成 macOS 打包与验收记录归档
