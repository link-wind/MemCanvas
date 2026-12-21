## Why

经过 v0.2 到 v0.5 的连续迭代，MemCanvas 的核心产品形态（极简多 Agent 对话工作台 + 可审计项目记忆 + MCP）已经跑通，但底层代码库同时背负了**四代只加不退的架构层**（论文研究对比后端、旧自带 Python LLM Runtime 与云端模型网关、旧画布绑定计划、以及 v0.4 表单控制台）：应用代码已膨胀至 ~7.5 万行、36 张 SQLite 表与 139 条 HTTP 路由，单个 `app.py` 达 2,325 行 / 120 条路由，前端用 4 套混用通道和 16 处 `window.dispatchEvent("mc:bot-updated" / "mc:task-updated")` 拼状态，导致 P3 单个小功能就牵动 42 个文件。

对照本地 Orca 源码的系统架构纪律（领域模块化 RPC 与自动契约、`RevisionClock` 统一事件流 + 按 ID 精准订阅、统一 Agent 驱动 + 极薄 CLI 方言、`Project/Workspace` 一等公民、以及「只减不增」的静态架构棘轮），现在正是开展 **v0.6 架构偿债与边界重划** 的最佳窗口：在守住历史工作区零破坏与核心记忆算法资产的前提下，完成彻底减重与解耦，让后续多仓库、多 Agent 自治与常驻后台运行具备清晰可扩展的地基。

## What Changes

- **引入架构棘轮门禁并退役历史死重（减重约 35%–40%）**
  - 建立 3 条自动化静态棘轮检查（单文件行数基线只减不增：`.py`/`.ts` ≤ 350 行、`.tsx` ≤ 400 行；首屏懒加载分包闸门；禁止跨组件 `CustomEvent` 与整表高频订阅），防止拆分后的模块二次膨胀。
  - 将论文对比评测后端（`packages/memcanvas-core/src/memcanvas/backends/` 中非产品核心的 7 个 RAG/A-MEM/RAPTOR 后端，及 `benchmarks/`、`experiments/`、`paper/` 引用边界）剥离出 `memcanvas-core` 产品主包。
  - **BREAKING（移除已废弃内置网关与旧计划创建）**：彻底退役旧自带 Python LLM Runtime（`runtime/llm.py`、`gateway.py`、`async_runtime.py`、`agent_runtime.py`、两份重复 `toolsets.py` 合计 ~4,100 行）及 `/api/providers*`、`/api/models` 云网关路由；退役旧画布计划写入路径与前端 `features/plans/`（保留旧 SQLite 表的只读历史查阅兼容）。
- **模块化后端领域路由与统一本机 CLI 方言架构**
  - 将 2,325 行的 `app.py`（120 条路由）拆为 6 个单一职责领域 Router（`projects`、`memory`、`sessions`、`orchestration`、`git`、`system`），`app.py` 回归 <150 行纯装配入口。
  - 将 1,222 行的 `run_manager.py` 拆清三层边界：**无状态接入层**、**独立 `SessionRuntime` 运行时**、**纯持久化仓储**；把 `coding/` 抽象为统一 `AgentDriver` + 极薄 CLI 方言插件（`dialects/codex.py`、`claude.py`、`gemini.py`、`acp.py`），后续接入新 CLI 工具只需新增单个小方言文件。
  - 预留独立本地常驻引擎端点接口（借鉴 Orca 原子端点交接原则，不强求首期立刻重写 PTY 或跨机器中继）。
- **单一真相源状态同步与自动生成强类型契约**
  - 由 FastAPI OpenAPI Schema 自动生成前端 `api/schema.generated.ts` 与强类型客户端，取代 1,806 行手写 `types.ts` + 1,377 行 `client.ts`。
  - 引入单调 `RevisionClock` 统一 WebSocket 事件流（增量推送 + 单源失效），前端收敛为按实体 ID 精准订阅的 keyed store，彻底清除 16 处 `mc:bot-updated` / `mc:task-updated` 自定义事件与多路轮询竞态。
- **顶层领域模型从 `canvas_id` 升格为 `project_id`**
  - 引入 `projects` 作为顶层一等实体（同等支持 Git 仓库与普通文件夹工作区），`sessions`、`worktrees`、`tasks`、`bots` 与 `memory_graphs` 平行挂在项目下，消除“开聊前必须先建画布”的底层倒置。
  - 老工作区打开时自动无损建立默认 `project` 并挂载既有 `canvases` 与全部历史记录，不丢数据、不破坏既有 MCP 与画布深链。

## Capabilities

### New Capabilities

- `architecture-ratchets-and-retirement`: 自动化静态架构棘轮门禁（文件行数只减不增基线、懒加载分包与状态订阅检查）以及研究评测代码、旧自带 LLM Runtime 与旧画布计划写入路径的安全退场与只读历史兼容规范。
- `modular-runtime-and-agent-dialects`: 后端按 6 大领域拆分 Router、解耦的 `SessionRuntime` 与统一 `AgentDriver` + 极薄 CLI 方言插件架构，以及向用户级本地常驻引擎平滑演进的原子端点边界。
- `revisioned-sync-and-typed-contracts`: 基于 OpenAPI 自动生成的前后端强类型契约、后端单调 `RevisionClock` 统一事件流，以及前端按实体 ID 精准订阅的 keyed store（零 `CustomEvent` 总线、零整表高频订阅）。
- `project-first-domain-model`: 以 `project_id` 为一等公民的顶层领域模型（同等支持 Git 与普通文件夹、画布作为项目记忆图谱视图），覆盖多项目切换、无画布直接对话及历史 `canvas_id` 工作区的零破坏自动迁移。

### Modified Capabilities

<!-- openspec/specs/ 下尚无主基线规格；上述 4 项作为 v0.6 架构重构增量规格，完整承接 minimal-chat-first-workbench 的所有用户可见体验与安全底线。 -->

## Impact

- **核心与服务层（`packages/memcanvas-core/`、`packages/memcanvas-server/`）**：剥离研究对比后端至独立可选包；退役旧自带 LLM Runtime 与重复 `toolsets.py`；拆分 `app.py`、`run_manager.py`、`sqlite_store.py`、`repo_sync.py`；新增 `projects` 增量表及平滑迁移、`RevisionClock` 事件流、以及 `coding/dialects/` 方言体系。
- **MCP 服务（`packages/memcanvas-mcp/`）**：保持全部既有 MCP 工具向后兼容，新增按 `project_id` 寻址的平滑支持，与桌面端共用同一来源过滤与项目记忆层。
- **桌面前端（`apps/desktop/`）**：移除 `features/plans/` 与 `usePlanStore.ts`；拆分超大文件（`CanvasBoard.tsx`、`useCanvasStore.ts`、`NodeInspectorTab.tsx`、`ApprovalReviewCard.tsx`、`TaskPlanWorkbench.tsx`）；引入 OpenAPI 类型生成、keyed store 与统一 Revision 同步，清除全部 `mc:bot-updated` / `mc:task-updated` `CustomEvent`。
- **工程治理与测试（`scripts/`、`tests/`、`apps/desktop/e2e/`）**：新增架构棘轮脚本接入本地与 CI 校验；按 Orca 测试哲学收敛脆弱的 UI 文案胶水测试，保留高价值不变量单测与核心 Golden E2E 闭环；全程在独立构建与临时工作区验证，不改动已安装应用或用户真实工作区。
