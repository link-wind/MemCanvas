## Context

本设计承接 [proposal.md](./proposal.md) 的架构偿债与边界重划目标，落地 4 项新增规格：[architecture-ratchets-and-retirement](./specs/architecture-ratchets-and-retirement/spec.md)、[modular-runtime-and-agent-dialects](./specs/modular-runtime-and-agent-dialects/spec.md)、[revisioned-sync-and-typed-contracts](./specs/revisioned-sync-and-typed-contracts/spec.md) 与 [project-first-domain-model](./specs/project-first-domain-model/spec.md)。架构模式吸收自本地 Orca 源码的系统分层实践（[~/Code/orca](/Users/linkwind/Code/orca) 的 `dispatcher.ts`、`revisioned-state.ts`、`event-listener-fanout.ts`、`acp-dialects/`、`daemon/AGENTS.md`、`store/AGENTS.md`、`check-max-lines-ratchet.mjs`），并按 MemCanvas 的体量与定位做裁剪，避免照搬超大规模复杂度。

### 现状度量与保留资产

基于 v0.5 现状代码扫描（不含 `tests/`、`benchmarks/`、`experiments/`）：应用代码共 **74,828 行**（Python 36,378 行 + TypeScript 38,450 行）、**36 张 SQLite 表**、**139 条 HTTP 路由**、**16 处**跨组件 `window.dispatchEvent(new CustomEvent("mc:bot-updated" | "mc:task-updated"))`。

必须完整保留并抽离复用的核心资产：
- **记忆引擎内核**：[canvas_engine.py](../../../packages/memcanvas-core/src/memcanvas/engine/canvas_engine.py)、[context_compiler.py](../../../packages/memcanvas-core/src/memcanvas/compiler/context_compiler.py)、代码引用 SHA-256 漂移检测与来源隔离 SQL（[sqlite_store.py](../../../packages/memcanvas-core/src/memcanvas/storage/sqlite_store.py)）。
- **对外 MCP 协议层**：[packages/memcanvas-mcp/](../../../packages/memcanvas-mcp/)。
- **本机 CLI 桥接与工作树隔离**：[codex_app_server.py](../../../packages/memcanvas-server/src/memcanvas_server/coding/codex_app_server.py)、[accounts.py](../../../packages/memcanvas-server/src/memcanvas_server/coding/accounts.py)、[worktree.py](../../../packages/memcanvas-server/src/memcanvas_server/coding/worktree.py)、[turn_diff.py](../../../packages/memcanvas-server/src/memcanvas_server/coding/turn_diff.py)、[relay.py](../../../packages/memcanvas-server/src/memcanvas_server/orchestration/relay.py)、[follow_up.py](../../../packages/memcanvas-server/src/memcanvas_server/orchestration/follow_up.py)、[ambient.py](../../../packages/memcanvas-server/src/memcanvas_server/orchestration/ambient.py)。
- **v0.5 极简前端原语与全页设置**：[features/chat/](../../../apps/desktop/src/features/chat/) 与 [features/settings/](../../../apps/desktop/src/features/settings/)。

## Goals / Non-Goals

**Goals:**
- 通过 3 条自动化静态棘轮建立「只减不增」的架构纪律，把历史包袱安全清理约 35%–40% 且防止二次腐化。
- 把 `app.py`（2,325 行 / 120 路由）与 `run_manager.py`（1,222 行）拆解为清晰领域边界，所有本机编码 CLI 统一走 `AgentDriver` + 极薄方言层。
- 用 OpenAPI 自动生成前端契约 + 单调 `RevisionClock` WebSocket 统一事件流 + 按实体 ID 精准订阅的 keyed store，彻底清除四套同步通道与 16 处 `CustomEvent`。
- 将顶层领域实体从 `canvas_id` 升格为 `project_id`，平等支持 Git 仓库与普通本地文件夹，保证历史 SQLite 工作区零损迁移与 MCP 兼容。

**Non-Goals:**
- **不更换语言与桌面栈**：继续沿用 Python + SQLite + Tauri 2 + React 19，不重写为 Electron + Node。
- **不照搬 Orca 的平台广度**：不做云端移动中继、WSL 桥接、Jira/Linear/Slack/Google 连接器、内置浏览器、或完整交互式 PTY 终端仿真器。
- **不过度碎片化**：不拆出 200+ 微小目录，保持 6 个后端领域路由、4 个 CLI 方言与 6–8 个前端功能域的适中粒度。
- **不破坏现有 v0.5 用户体验与数据**：不改动 `/Applications/MemCanvas.app` 或用户个人工作区。

## Decisions

### 1. 三条静态架构棘轮（Ratchets）与精确可退役清单

**决策**：先立门禁、再拆旧代码。参考 Orca 的 [check-max-lines-ratchet.mjs](/Users/linkwind/Code/orca/config/scripts/static-analysis/ratchets/source-budget/check-max-lines-ratchet.mjs)，在 `scripts/ratchets/` 建立 3 条自动化门禁并接入本地检查与 CI：

1. **单文件行数棘轮（`check_max_lines.py`）**：预算 `.py`/`.ts` ≤ 350 非空有效行、`.tsx` ≤ 400 行、测试 ≤ 800 行；现存超大文件登记进 `config/ratchets/max-lines.baseline`（按文件记录当前上限），**只允许基线收缩（`--prune`），严禁新增超限文件或把基线内文件再写长**。
2. **首屏分包与模块边界棘轮（扩展 `check-chat-bundle.mjs`）**：继续强制 `TaskPlanWorkbench`、`RepoPage`、`vendor-flow`、`vendor-elk` 零静态进入首屏或 `BotHome`；同时禁止 `memcanvas-core` 反向导入研究依赖组或 `memcanvas-server`。
3. **前端状态反模式棘轮（`check_frontend_boundaries.mjs`）**：禁止新增 `window.dispatchEvent(new CustomEvent("mc:..."))` 与整表订阅高频 `runsById` / `sessionsById` Map（冻结现存点位到基线，R3 完成后基线归零）。

**精确可退役 / 剥离清单**：

| 模块 / 路径 | 现状规模 | 处理策略 | 兼容与替代 |
|---|---:|---|---|
| `packages/memcanvas-core/src/memcanvas/backends/{amem,dense_rag,filesystem,flat_graph,long_context,raptor,retrieval}.py` | 7 个文件 | 迁出 `memcanvas-core` 至独立可选目录 `research/memcanvas-eval/` | 仅研究评测按显式命令引用，桌面与 MCP 零依赖 |
| `packages/memcanvas-core/src/memcanvas/runtime/{llm,gateway,async_runtime,agent_runtime,toolsets}.py` | ~3,700 行 | 彻底退役（保留轻量的错误/事件类型定义） | 全栈统一走本机 CLI `AgentDriver`；测试改用轻量 `ScriptedDialect`；`composition.py` 抽 1 个可调用协议替代 `ProviderGateway` 强耦合 |
| `packages/memcanvas-server/src/memcanvas_server/toolsets.py` | 890 行 | 退役（仅把 `sanitize_artifact_filename` 移入 `artifacts` 辅助模块） | 原文件仅供旧内置 Runtime 使用 |
| `app.py` 中 `/api/providers*` 与 `/api/models` 路由 | 4 条路由 | 移除 | 已由 `/api/coding-agents` 与本机 CLI 账户体系替代 |
| 旧画布计划写入路径（`POST /api/canvases/{cid}/plans`、`start/pause/cancel/verify/retry`）与前端 `features/plans/`、`usePlanStore.ts` | 6 路由 + 4 文件 | 退役写入入口并删除前端创建页 | **保留** SQLite `orchestration_plans` / `plan_node_runs` 表与只读 `GET /api/plans/{plan_id}` 归档查看，老工作区历史零丢失 |
| 旧表单与重复检查器冗余（`AgentRunTab.tsx`、`ApprovalReviewCard.tsx` 重复分支、`desk.css`/`coordination.css` 残留） | ~2,000+ 行 | 拆解并收敛至 `features/chat/` 共享原语 | 仅在独立画布高级检查器按需加载 |

**备选方案与取舍**：曾考虑保留旧内置 Python LLM Runtime 作为“离线单测模拟层”，但这迫使生产包背负 4,100+ 行死代码和双轨分支（`if executor == "builtin": ... else: ...` 遍布 `run_manager.py`、`follow_up.py`、`routes.py`）。用一个 120 行的 `ScriptedDialect` 接入统一的 `AgentDriver` 接口，既删掉全部生产双轨代码，又让测试路径 100% 贴近真实 CLI 运行链路。

### 2. 目标分层蓝图：6 领域 Router + `SessionRuntime` + `AgentDriver` 方言层

```mermaid
flowchart TD
    UI["Desktop Thin UI (React 19 + Keyed Store + OpenAPI Generated Client)"]
    SYNC["Single Revisioned WS Stream + 6 Domain FastAPI Routers"]
    RT["SessionRuntime (Processes, Locks, Interaction Queue, Turn Diff Cache)"]
    ORCH["Orchestration (Draft/Confirm, Relay, Follow-Up, Ambient Memory, Cycle)"]
    DRV["AgentDriver Interface + Thin Dialects (codex / claude / gemini / acp / scripted)"]
    CORE["memcanvas-core (Projects, Memory Graph, Snapshots, Drift, Context Compiler, SQLite)"]
    MCP["memcanvas-mcp (stdio MCP Server sharing memcanvas-core & Provenance)"]

    UI <--> SYNC
    SYNC --> RT
    SYNC --> ORCH
    SYNC --> CORE
    ORCH --> RT
    ORCH --> CORE
    RT --> DRV
    MCP --> CORE
```

- **拆分 `app.py`（2,325 行 → <150 行装配入口）**：在 `packages/memcanvas-server/src/memcanvas_server/routers/` 下建立 6 个单一职责 FastAPI `APIRouter`：
  1. `projects.py`：工作区打开、项目列表/切换、目录/Git 绑定、项目设置与备份导出。
  2. `memory.py`：画布节点/边、快照版本对照、漂移同步、影响面分析、上下文编译、记忆候选审核、胶囊与语料只读。
  3. `sessions.py`：Bot 主页视图、会话 CRUD、运行启动/取消/补充指令、历史回放、审批与提问响应。
  4. `orchestration.py`：协作任务、草案、确认、`/relay` 代答、`/follow-up` 追问、复盘与自动化规则（整合现有 `orchestration/routes.py` 与 `reviews.py`）。
  5. `git.py`：受管 Worktree 租约、单文件内联差异 `turn_diff`、文件树与分支集成。
  6. `system.py`：健康检查、本机 CLI 账户检测、已退役旧计划只读归档视图、静态资源挂载。
- **拆分 `run_manager.py`（1,222 行）与统一 `AgentDriver`**：
  - `runtime/session_runtime.py`：纯粹管理活跃运行句柄、异步仓库锁协调、待处理交互队列与回合前差异缓存；不直接拼接 HTTP 响应或解析 CLI 原始文本。
  - `coding/driver.py`：定义统一的 `AgentDriver` 协议与 `DriverCapabilities` 能力声明（`streaming`、`steering`、`approvals`、`questions`、`native_resume`、`context_usage`、`account_probe`、`writable_modes`）。
  - `coding/dialects/{codex,claude,gemini,acp}.py`：每个本机 CLI 一个 100–300 行的小方言模块，封装命令拼装、JSON/JSON-RPC 事件归一化、配额/错误识别和会话恢复键格式；不支持某能力时由 `SessionRuntime` 按 `DriverCapabilities` 确定性降级（如原生恢复退回 `hydrated_replay`）。
- **面向常驻本地引擎的原子端点边界（`runtime/endpoint.py`）**：
  - 借鉴 Orca [daemon/AGENTS.md](/Users/linkwind/Code/orca/src/main/daemon/AGENTS.md) 的原子所有权协议，抽离引擎监听地址与生命周期接口（私有 `.p<hex>` 临时端点 → `link` 抢占 → 连接探活证明旧进程死亡 → 单次 `rename` 接管 → 退出不误删已被接管的规范端点），将 HTTP/WS 与运行态彻底解耦，为后续从「单窗口短生命周期 sidecar」平滑升级到「用户级常驻本地引擎」做好接口预留。

**备选方案与取舍**：不在此阶段强制引入全新独立后台 daemon 进程管理器或替换 PyInstaller sidecar 启动方式，避免一次性叠加进程守护复杂度与架构重构风险；先把进程内三层边界和原子端点协议抽干净，下一步升级常驻引擎就是纯外围替换。

### 3. OpenAPI 自动契约 + `RevisionClock` 统一同步 + 前端 Keyed Store

- **单一权威契约（OpenAPI Codegen）**：
  - 新增 `scripts/export_openapi.py` 导出 FastAPI OpenAPI 3.1 JSON 至 `packages/memcanvas-server/openapi.json`（含所有 6 个 Router 与 WS 事件信封 Schema）。
  - 前端接入 `openapi-typescript`（仅 `devDependencies`，零运行时体积）自动生成 `apps/desktop/src/api/schema.generated.ts`，并拆出轻量按域封装的 `apps/desktop/src/api/client.ts`（目标 <350 行）；新增漂移校验脚本，服务端 Schema 变动未同步生成时直接报错。
- **后端单调 `RevisionClock` 统一事件流**：
  - 新建 `packages/memcanvas-server/src/memcanvas_server/runtime/event_bus.py`，维护每项目单调递增整数 `RevisionClock` 与共享扇出监听器，所有变更统一发出：
    ```json
    { "rev": 42, "project_id": "proj_1", "scope": "session|task|attempt|memory|git", "entity_id": "...", "kind": "...", "payload": {} }
    ```
  - 实时流（WebSocket）按 `project_id` 订阅并支持断线携带 `since_rev` 补齐或触发单次版本化快照对齐；客户端记录 `appliedRev`，**丢弃任何 `rev < appliedRev` 的迟到旧响应**。
- **前端 Keyed Store 与超大文件拆解**：
  - 参考 Orca [store/AGENTS.md](/Users/linkwind/Code/orca/src/renderer/src/store/AGENTS.md)，新增 `apps/desktop/src/stores/keyed.ts`（提供 `useEntityEntry(store, recordKey, id)`、`replaceEntries(draft, changedIds)`），对 `sessionsById`、`runsById`、`tasksById`、`attemptsById` 执行按 ID 精准订阅与不可变局部更新。
  - 删除全部 16 处 `window.dispatchEvent(new CustomEvent("mc:bot-updated" | "mc:task-updated"))`，全部收敛为 `runtimeSync` 单源驱动。
  - 按单文件 400 行棘轮逐步拆分现存前端超大文件：`CanvasBoard.tsx`（2,283 行）、`useCanvasStore.ts`（1,485 行）、`NodeInspectorTab.tsx`（1,176 行）、`ApprovalReviewCard.tsx`（1,025 行）、`TaskPlanWorkbench.tsx`（1,529 行）。

### 4. 顶层领域模型升级：`Project` 一等公民与零破坏旧库迁移

- **增量 SQLite 模型**（严守只加不破坏原则）：
  - 新增 `projects` 表：
    ```sql
    CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        root_path TEXT,
        kind TEXT NOT NULL CHECK(kind IN ('git', 'folder', 'virtual')),
        default_canvas_id TEXT REFERENCES canvases(id) ON DELETE SET NULL,
        archived INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    ```
  - 通过 `AGENT_COLUMN_MIGRATIONS` 为 `canvases`、`workbench_bots`、`agent_sessions`、`coordination_tasks`、`execution_checkouts` 追加可空列 `project_id TEXT` 及对应索引。
- **平等支持 Git 仓库与普通文件夹**：
  - 打开任何本地文件夹或 Git 仓库时，系统原子确保存在对应的 `project` 记录与默认协调者 Bot，并按需懒建默认记忆图谱（`default_canvas_id`）；用户无需先点「新建空白画布」即可直接开始对话、分析与记忆采纳。
  - 多项目切换在左侧项目栏按 `project_id` 隔离会话、工作者、待办、草稿与记忆视图。
- **历史工作区零损自动迁移与双寻址兼容**：
  - 打开 v0.5 及更早数据库时，在单个 SQLite 事务内自动创建默认 `project`（名称取原工作区名，若已绑定仓库则 `kind='git'` 否则 `'folder'`，`default_canvas_id` 指向首个活跃画布），并将既有 `canvases`、`workbench_bots`、`agent_sessions`、`coordination_tasks`、`execution_checkouts` 的 `project_id` 原子回填；**不修改任何既有主键、画布 ID、节点内容、运行记录或历史快照**。
  - API 同时支持新路径 `/api/projects/{project_id}/*` 与兼容别名 `/api/canvases/{canvas_id}/*`；`memcanvas-mcp` 的全部工具新增可选 `project_id` 参数（未传 `canvas_id` 时自动解析到该项目的 `default_canvas_id`），保持外部 Agent 零破坏升级。

### 5. 五阶段安全演进路线（R0 → R4）

| 阶段 | 主题 | 核心目标 | 出口门禁 |
|---|---|---|---|
| **R0** | 架构棘轮与研究层剥离 | 落地 3 条静态棘轮脚本与基线；剥离 7 个研究对比后端出 `memcanvas-core`；精简高价值测试基线 | 无研究依赖组下核心包/服务/MCP 全绿；棘轮门禁 CI 可运行且可拦截模拟违规 |
| **R1** | 退役旧自带 Runtime 与旧画布计划 | 移除 `llm.py`/`gateway.py`/`async_runtime.py`/重复 `toolsets.py`、`/api/providers*` 与 `features/plans/`；引入 `ScriptedDialect` 测试夹具；保留旧计划只读归档 | 后端/前端代码净减少 ≥ 4,500 行；旧工作区历史计划只读可读、数据零改写 |
| **R2** | 拆解后端巨石与统一 CLI 方言层 | `app.py` 拆为 6 个领域 Router（<150 行装配）；`run_manager.py` 拆清 `SessionRuntime` + `AgentDriver` + `dialects/{codex,claude,gemini,acp}` + 原子端点接口 | 所有新后端模块满足 ≤350 行棘轮；接入模拟新方言无需改动编排器与前端 |
| **R3** | OpenAPI 自动契约、`RevisionClock` 与 Keyed Store | OpenAPI 自动生成 `schema.generated.ts`；上线单调 `RevisionClock` 统一 WS 事件流；前端按 ID 精准订阅并清零 16 处 `CustomEvent`；拆解前端超大组件 | `CustomEvent` 归零；高频流式渲染单测证明无关行 0 次重渲染；契约漂移检查通过 |
| **R4** | `Project` 一等公民升级与全量验收 | 落地 `projects` 表与零损自动迁移、普通目录免建画布直聊、多项目切换与 MCP `project_id` 兼容；全量 Golden E2E、分包审计与棘轮基线收缩验证 | 全套回归通过；老库迁移逐行校验零损；棘轮基线较 R0 显著收缩 |

## Risks / Trade-offs

- **[退役旧内置 Python LLM Runtime 导致大量既有 pytest 夹具失效]** → 在 R1 先落地轻量 `ScriptedDialect`（直接实现 `AgentDriver` 接口），将仍具产品价值的安全/编排/记忆测试平滑切到 `ScriptedDialect`，同步删除已过时的云端网关胶水测试，避免测试覆盖下滑。
- **[`composition.py` / `composition_validator.py` 中对 `ProviderGateway` 的可选引用断链]** → 将其依赖抽象为极薄的 `Callable` 文本补全协议，默认无需外部网关即可运行确定性图谱编译，研究脚本按需注入自己的实现。
- **[引入 `projects` 层级破坏既有 MCP 配置或画布深链]** → 严守纯增量 SQLite 迁移与双寻址兼容（`project_id` 与原有 `canvas_id` 同时有效），并在 R4 用含多画布、旧计划、受管工作树和快照的 v0.5 数据库副本做逐行哈希不变校验。
- **[前端超大组件（如 `CanvasBoard.tsx` 2,283 行）一次性重写引入画布回归]** → 借助 `max-lines` 棘轮基线机制分模块渐进抽离（布局 hook、节点操作层、选择/批量工具栏），每次拆完立即执行 `--prune` 收缩基线并跑画布 E2E，不搞一次性高风险大重写。
- **[重构引入新的第三方依赖拖慢首屏或增大打包体积]** → OpenAPI 代码生成工具仅置于 `devDependencies`，生产运行时零新增重量级依赖；由 `check-chat-bundle.mjs` 守住首屏与 `BotHome` 静态依赖红线。

## Migration Plan

1. **只增不改的数据库演进**：在 `schema.py` 中新增 `projects` 表，并在 `AGENT_COLUMN_MIGRATIONS` 中为既有 5 张主表追加可空 `project_id` 列；老工作区首次打开时在单个事务中创建默认 `project` 并回填 `project_id`，保留全部历史表（含只读归档的 `orchestration_plans` / `plan_node_runs`）与既有主键不动。
2. **分阶段独立可验证提交**：R0 → R4 每阶段保持构建、单测与 Golden E2E 全绿，任何阶段发现问题均可独立回滚而不卡死主干；R1 退役旧接口前先确保前端与 MCP 零调用。
3. **隔离验证与交付底线**：全程使用临时目录、独立 SQLite 副本与隔离 Cargo 构建目录验证，绝不改动用户已安装应用或个人真实工作区。
