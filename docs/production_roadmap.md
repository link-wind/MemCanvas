# MemCanvas v1.0 生产化与 Coding Control Plane 演进方案

> Status: Drafted & Aligned · Target Milestone: **v1.0 Production-Ready Workbench & Coding Orchestrator**  
> Scope: Architecture & Contractual Memory Control Plane + External Coding Agent Orchestration (`claude` / `codex` / `agy` / `dsh`)  
> Companion Docs: [architecture.md](architecture.md) · [research_blueprint.md](research_blueprint.md)

---

## 1. 产品定位与 v1.0 生产验收标准

### 1.1 目标定位
将 **MemCanvas** 从“研究原型 + 独立画布”推进为个人开发者与小团队日常可信赖的 **Local-First 架构与契约记忆控制面（Architecture & Contractual Memory Control Plane）**：

- **初始化即建图**：新项目或已有仓库通过 MemCanvas 初始化，沉淀顶层模块架构（`module`）、设计权衡（`decision`）、关键红线（`evidence` + `qualifies`/`contradicts`）、源码锚点（`code_ref` + 行级 SHA-256）以及跨会话工程规则（`MEMORY.md`）。
- **边开发边演化**：无论代码是在外部 IDE/CLI 编写，还是在 MemCanvas 桌面端内置的 `Code Mode` 执行，源码变更都会通过 `git diff` + SHA-256 漂移检测 + `trace_impact` 反向驱动架构图更新，避免文档腐化与“拆东墙补西墙”。
- **编排而不重造轮子**：桌面端新增 `Code Mode`，但**不从零自研重型 Coding Harness**，而是通过统一编排层直接驱动本机成熟 Coding Agent（**Claude Code**、**Codex CLI**、**Antigravity (`agy`)**、**DeepSeek Harness (`dsh`)** 及通用 ACP/CLI），把 MemCanvas 的预算化编译上下文与强制风险指针（`system_caveat_refs`）注入执行环节。

### 1.2 v1.0 生产可用验收定义（Definition of Done）
满足以下 5 条硬性标准，即可宣告 MemCanvas 达到 v1.0 生产可用：

1. **零命令行配置、开箱即用**：桌面安装包内置独立 Sidecar（不依赖本机 `.venv`/`uv`），界面内通过 OS Keychain 安全配置 Provider/API Key，自动探测本机 Coding CLI。
2. **数据可靠、状态一致**：SQLite WAL + 增量迁移安全演进；支持一键导出与整库备份恢复；外部 MCP 写入后桌面端实时自动刷新；服务崩溃重启后孤立任务自动自愈。
3. **安全边界闭合**：Web/Docker 模式下限制工作区根目录白名单、非 loopback 强制 Token 鉴权、收紧 Tauri CSP、严格执行 `code_ref` 根隔离与 SSRF/HTML 沙箱防护。
4. **开发全链路闭环**：支持 `绑定仓库 → 一键初始化画布 → Architect 推演 / Code Mode 写代码（直写或 Worktree 隔离可选）→ 自动检测代码漂移与影响面 → 审批同步画布`。
5. **自动化验证兜底**：CI 分支对齐且全绿，具备核心后端单测、前端组件测试以及浏览器 E2E 冒烟回归。

---

## 2. 当前项目状态精准对齐（Baseline）

基于代码库现状（含工作区最新改动），现有基础与缺口对照如下：

| 维度 | 当前已完成（可复用基石） | 距离 v1.0 的核心缺口 |
| :--- | :--- | :--- |
| **核心图与记忆引擎** (`memcanvas-core`) | 通用多模态节点/进度/6 类附件；`code_ref` 行级 SHA-256 漂移检测（`artifacts.py`）；确定性 Contract Linter 与 `system_caveat_refs` 递归透传；层级折叠 `compact_subcanvas`（`compaction.py`）；预算化 `ContextCompiler`；`trace_impact` DAG 影响追踪。 | `ContextCompiler` / `detail_index` 尚无向量语义召回；`ChatMessage` 尚不支持多模态视觉块（图片输入）。 |
| **服务层与交互运行时** (`memcanvas-server`) | 异步流式 `AsyncAgentRuntime` SSE；3 档安全模式；HITL 审批与 `ask_user` 问答卡；节点与边完整 CRUD（含 `PATCH/DELETE /edges/{edge_id}`）；多轮会话压缩与 `MEMORY.md`；OTLP 导出；Wave 1 安全加固（路径穿越、SSRF、Artifact CSP、WS Origin）。 | 缺少 `Workspace ↔ Git Repo` 一等绑定；缺少 `init_from_repo` 与 `sync_drift`；缺少 `CodingAgentRunner` 编排层；`/api/workspace/open` 缺根目录白名单；Docker 缺非 loopback 强制鉴权；重启残留 `running` run 未自愈；MCP↔Server 跨进程无自动刷新。 |
| **MCP 插件** (`memcanvas-mcp`) | 标准 stdio JSON-RPC 2.0，支持 6 个核心原语（已同步 `import_capsule_id`、`compact_node_ids`、`delete_canvas` 与结构化 `MemCanvasError`）+ 2 类 Resources + 插件模板。 | 尚未暴露 `MEMORY.md` 读写与 `sync_drift`；暂未支持 Streamable HTTP。 |
| **桌面端与 Web 工作台** (`apps/desktop`) | React 19 + Tailwind v4 + Zustand + React Flow + `elkjs`；多模态节点卡、正交避障边 `SmartAvoidEdge`、安全 HTML 沙箱 `SafeHtmlFrame`、Linter 打包弹窗、Capsule Diff、层级树视图、Tauri Sidecar 握手、已收紧 Tauri CSP、`open_external_url` 与 Keychain 后端命令。 | 缺少 `Architect / Code` 双模式切换；缺少 `SettingsModal`（OS Keychain 尚未接入 UI）；缺少画布 Undo/Redo 与导出/备份；`src-tauri/binaries/` 为空（未打包独立 Sidecar）。 |
| **工程与测试卫生** | 21 个后端 pytest 文件 + Vitest + Rust `cargo test` + GitHub Actions CI（Python / Frontend / Rust）。 | 工作区有大量待整理提交改动；`.github/workflows/ci.yml` 监听 `main` 而本地分支为 `master`；缺少端到端（E2E）冒烟测试。 |

---

## 3. 目标系统架构

```mermaid
flowchart TB
  subgraph UI["MemCanvas Workbench (Tauri v2 / Web)"]
    CANVAS["Interactive Canvas\n(Nodes · SmartAvoidEdge · Drift Badges · Impact Ripple)"]
    COPILOT["Right Copilot (Dual Mode)\nArchitect Mode | Code Mode"]
    SETTINGS["Settings & Sync\n(Keychain · Repo Binding · CLI Probe · MEMORY.md)"]
  end

  subgraph SERVER["memcanvas-server (FastAPI + RunManager)"]
    API["REST + SSE + WebSocket EventHub\n(Cross-Process WAL/Seq Watcher)"]
    ARCH["Architect Runtime\n(AsyncAgentRuntime · HITL · ask_user)"]
    RUNNER["CodingAgentRunner\n(Contract Packet · Direct / Worktree · Event Normalizer)"]
    SYNC["Repo & Drift Sync Service\n(init_from_repo · git diff · SHA-256 · trace_impact)"]
  end

  subgraph DRIVERS["Local Coding Agents (Pluggable Adapters)"]
    CLAUDE["Claude Code\n(claude -p --output-format stream-json)"]
    CODEX["Codex CLI\n(codex exec --json)"]
    AGY["Antigravity\n(agy -p --output-format stream-json / agy acp)"]
    DSH["DeepSeek Harness\n(dsh --profile headless / custom)"]
  end

  subgraph STORAGE["Local Workspace + Bound Git Repo"]
    DB[("SQLite WAL + FTS5\n(Canvases · Capsules · Runs · Spans)")]
    MEM["MEMORY.md & skills/*.md"]
    REPO[("Target Project Git Repo\n(Direct Branch or git worktree)")]
  end

  MCP["External Host Agents via memcanvas-mcp"]

  UI <--> API
  API --> ARCH & RUNNER & SYNC
  ARCH --> DB & MEM
  RUNNER --> CLAUDE & CODEX & AGY & DSH
  CLAUDE & CODEX & AGY & DSH --> REPO
  RUNNER -. "Post-Run Drift Hook" .-> SYNC
  SYNC --> REPO & DB
  MCP <--> DB
  DB -. "events.seq poller" .-> API
```

---

## 4. 核心模块详细设计

### 4.1 Workspace ↔ Git Repo 绑定模型
将 MemCanvas 工作区元数据（`workspace.json`）升级为可绑定真实本地代码仓库，同时保持“无仓库也能纯画布/科研使用”的向后兼容：

```json
{
  "name": "my-project",
  "schema_version": 2,
  "default_actor": "human",
  "repo": {
    "root": "/abs/path/to/project-repo",
    "default_branch": "main",
    "ignored_globs": ["node_modules/**", ".venv/**", "dist/**", "target/**"],
    "default_execution_mode": "direct",
    "preferred_coding_agent": "claude",
    "auto_sync_drift_after_code_run": true
  }
}
```

- **受控代码根白名单联动**：`ServerState` 在解析 `allowed_code_roots` 时（对齐 `packages/memcanvas-core/src/memcanvas/engine/artifacts.py`），除工作区自身目录与 `MEMCANVAS_ALLOWED_CODE_ROOTS` 外，自动将已绑定的 `repo.root` 纳入白名单。未绑定仓库时保持严格隔离。
- **新增接口**：
  - `POST /api/workspace/bind-repo`：校验路径存在、检测是否为 Git 仓库并读取当前分支，持久化到 `workspace.json`；
  - `GET /api/workspace/repo-status`：返回 `bound`、`repo_root`、`branch`、`dirty_files`、`stale_code_ref_count`、`worktrees`。

### 4.2 项目初始化（`init_from_repo`）与开发期漂移同步（`sync_drift`）

#### A. 一键初始化工作流（`POST /api/canvases/init-from-repo`）
支持两种模式：
1. **新建项目模式（空仓库 / 初期构思）**：
   - Architect Agent 先通过 `ask_user` 选择卡确认目标形态、技术栈、核心约束与里程碑；
   - 自动创建顶层 `module` 架构图、`decision` 节点、风险红线 `evidence` 节点与 `MEMORY.md`；
   - 可选生成并写入仓库根目录的 `.mcp.json`（指向当前 MemCanvas 工作区）与 `AGENTS.md` / `CLAUDE.md` 片段，使外部 Coding Agent 启动即遵守契约。
2. **已有仓库导入模式**：
   - 先由确定性扫描器提取项目摘要（目录树、包清单 `pyproject.toml`/`package.json`/`Cargo.toml`、`README`、主要入口模块、Git 近期活跃目录），控制输入 Token 上限；
   - Architect Agent 生成初始分层架构画布，为关键模块自动挂载真实 `code_ref`（含行范围与 SHA-256 指纹）；若顶层节点过多，自动调用 `compact_subcanvas` 折叠子系统。

#### B. 开发期双向漂移同步（`POST /api/canvases/{canvas_id}/sync-drift`）
1. **确定性检测阶段（零 LLM）**：
   - 对比当前工作区所有活跃节点的 `code_ref` 附件与磁盘实时的 SHA-256 指纹，分类输出 `ok` / `stale` / `missing`；
   - 读取 `git status --porcelain` 与 `git diff --stat`，筛选出“被修改但尚未关联到任何画布节点”的新增/重要代码文件；
   - 对所有 `stale` 节点运行 `trace_impact`，计算出受波及的下游模块、决策与已打包胶囊。
2. **人机审批同步阶段**：
   - 画布顶部展示漂移计数徽章，点击打开 Drift Sync 抽屉/面板；
   - 支持两种同步方式：
     - **纯确定性一键刷新**：仅重算并更新用户确认无架构变更的 `code_ref` SHA-256；
     - **Agent 辅助架构同步**：把漂移清单和精简 `git diff` 喂给 Architect Agent，由其提出图更新补丁（更新模块说明、调整 `progress`、补充新 `decision`/`evidence` 节点、标记需重新打包的胶囊），经现有 `ApprovalReviewCard` 审批后原子落库。

### 4.3 桌面端 `Code Mode` 编排层设计

在 `packages/memcanvas-server/src/memcanvas_server/coding/` 下新建独立子包，**完整复用现有 `RunManager` 的 SSE 事件流、`agent_runs`/`agent_spans` 持久化、取消机制与 OTLP 导出**。

#### A. `CodingTaskPacket`（画布契约 → 编码指令编译包）
每次在 `Code Mode` 发起编码任务时，后端自动组装结构化上下文包：
- **目标范围**：用户指令 + `focused_node_id`（若从某模块节点发起）+ 关联 `code_ref` 文件列表；
- **编译上下文**：调用 `ContextCompiler.compile()` 生成的预算化上下游依赖与相邻 `decision`；
- **强制红线注入（不可静默省略）**：提取当前画布与相关导入胶囊的全部 `system_caveat_refs` 及 `contradicts`/`qualifies` 节点摘要，前置写入任务约束区块；
- **持久工程规则**：注入工作区 `MEMORY.md`；
- **完成回执要求**：要求 Coding Agent 在最终总结中列明修改文件、运行的验证命令及结果、以及是否存在违背既有契约的架构变更。

#### B. 工作目录策略（双模式按需切换）
用户在 `Code Mode` 输入框工具栏和设置页均可按需选择执行策略：

| 模式 | `execution_mode` | 适用场景 | 生命周期管理 |
| :--- | :--- | :--- | :--- |
| **当前分支直写** | `"direct"` | 日常小功能、修 Bug、顺手重构、与外部 IDE 协同查看实时修改 | 直接在 `repo.root` 执行；执行前记录 `HEAD` 与脏文件快照，结束后对比真实改动并触发 `sync_drift`。 |
| **Git Worktree 隔离** | `"worktree"` | 大型模块实现、探索性重构、并行多任务、避免污染主工作区 | 在 `<workspace_dir>/worktrees/<run_id>` 下创建 `git worktree add -b memcanvas/<slug> <base_ref>`；结束后展示完整 diff 与分支名，提供一键「合并回当前分支 / 打开目录 / 清理 Worktree」操作，异常取消时标记状态并支持清理。 |

#### C. 首批 4 大 Coding Agent 适配器矩阵 + 扩展协议

统一抽象 `CodingAgentAdapter`（`probe()` / `build_command()` / `parse_stream_line()` / `cancel()`）：

| 适配器 ID | 探测命令 / 路径 | 非交互流式调用方式 | 权限/沙箱映射（`read-only` / `ask` / `auto`） | 会话续聊支持 |
| :--- | :--- | :--- | :--- | :--- |
| **`claude`** | `claude`（支持自定义路径） | `claude -p --output-format stream-json --verbose` | `read-only` → `--permission-mode plan`；`ask` → 默认/受控工具集；`auto` → `--permission-mode acceptEdits`（或用户显式开启跳过确认） | `--resume <session_id>` |
| **`codex`** | `codex` | `codex exec --json -C <workdir>` | `read-only` → `-s read-only`；`ask` → `-s workspace-write`；`auto` → `-s workspace-write --approve-for-me`（高风险全放行需用户显式二次确认） | `codex exec resume <id>` |
| **`agy`** | `agy`（Antigravity CLI） | 主通道：`agy -p --output-format stream-json`；进阶双向交互通道：`agy acp`（Agent Client Protocol stdio）或 `--input-format stream-json` | `read-only` → `--mode plan`；`ask` → `--mode accept-edits --sandbox`；`auto` → `--mode auto`（支持透传 `--model` / `--effort`） | `--conversation <id>` |
| **`dsh`** | `dsh`（DeepSeek Harness，支持回退 `npx @deepseek-ai/dsh` 或配置自定义命令） | `dsh --profile <headless_profile>`（支持流式行/JSON 解析，配置化 profile 与参数模板） | 映射到对应的 `dsh` profile（如只读审查 profile vs 编码 headless profile），并在命令模板中显式可控 | 通过 profile / session 配置透传 |
| **`custom` / ACP** | 用户自定义二进制 | 标准 ACP stdio 或通用 NDJSON/PTY 流 | 由用户在设置页显式配置 | 按驱动能力声明 |

> **安全约定**：
> 1. 所有适配器默认禁止自动传递 `--dangerously-skip-permissions` / `--dangerously-bypass-approvals-and-sandbox`，仅当用户在 `SettingsModal` 显式勾选“允许无确认全自动执行”且当前模式为 `auto` 时才允许启用；
> 2. 所有外部子进程绑定父进程退出清理（`atexit` + `lifespan` shutdown 终止进程组），避免产生孤儿进程。

#### D. 事件归一化与统一可观测性
外部 Coding Agent 的流式输出统一映射为现有 `AgentEvent`（见 `packages/memcanvas-core/src/memcanvas/runtime/async_runtime.py`）：
- 文本/思考增量 → `llm.delta`
- 工具调用/终端命令执行 → `tool.called` / `tool.completed`（记录到 `agent_spans`）
- 最终结束 → `run.completed`（payload 附带 `git_diff_stat`、`changed_files`、`worktree_branch`、`drift_summary`）
- 取消/异常 → `run.cancelled` / `run.failed`

这意味着前端现有的 `AgentTraceList`、历史记录回看和 OTLP 导出**几乎零重写即可支持 `Code Mode`**。

### 4.4 跨进程实时同步与 MCP 对齐
1. **跨进程 EventBus 同步**：
   - `ServerState` 启动一个轻量 asyncio 后台任务，跟踪当前工作区 SQLite `events` 表的 `last_seen_seq`；
   - 当检测到外部进程（如 Claude Code / Codex / Antigravity / dsh 通过 `memcanvas-mcp`）写入新事件时，读取新增 `EventRecord` 并经由 `WebSocketEventHub` 推送到所有前端连接，同时自动跳过本进程已经广播过的 `seq` 避免重复推送。
2. **MCP Server 扩展**（`packages/memcanvas-mcp/src/memcanvas_mcp/server.py`）：
   - 在保留现有 6 个核心原语兼容的前提下，增量暴露：
     - `memcanvas_import_capsule`（跨画布挂载/升级版本胶囊）
     - `memcanvas_compact`（调用 `compact_subcanvas` 自动折叠过密子画布）
     - `memcanvas_memory`（读取/追加工作区 `MEMORY.md` 工程规则）
     - `memcanvas_sync_drift`（检测当前画布源码 `code_ref` 漂移并返回 `trace_impact`）
   - 后续补充可选 Streamable HTTP 传输，支持多客户端复用本地 Server 实例。

---

## 5. 分阶段实施清单与验收标准

### Phase 0：基线收口、安全护栏与跨进程同步（2–3 天）
- [x] **CI 分支对齐**：`.github/workflows/ci.yml` 的推送和拉取请求均覆盖 `main` 与 `master`。
- [x] **工作区路径白名单**：`POST /api/workspace/open` 校验解析后的路径是否位于 `MEMCANVAS_WORKSPACES_ROOT` 下。Tauri Sidecar 支持原生目录选择器选取的工作区，所有模式均拒绝文件系统根目录，已有回归测试。
- [x] **安全默认启动**：`memcanvas-server` 绑定非 loopback 且无 `MEMCANVAS_AUTH_TOKEN` 时默认拒绝启动。Docker 镜像由 `MEMCANVAS_SEED_DEMO` 控制演示数据，Compose 默认只将端口发布到本机回环地址。
- [x] **Tauri CSP 收紧**：`apps/desktop/src-tauri/tauri.conf.json` 的 `security.csp` 已配置严格策略（Wave 2 完成）。
- [x] **工作区状态自愈**：服务启动和切换工作区时，将遗留 `agent_runs.status = 'running'` 标记为 `interrupted`。
- [x] **跨进程事件监听**：按 `events.seq` 增量轮询并转发至 `WebSocketEventHub`，集成测试覆盖外部 MCP 写入和本地 REST 事件去重。

> **验收标准**：`uv run ruff check`、`uv run pytest`、`npm run build`、`npm test` 全部通过；外部进程执行 `memcanvas_mutate` 后桌面端 2 秒内自动更新画布。

---

### Phase 1：仓库绑定、项目初始化与开发期漂移同步（4–5 天）
- [x] **Workspace Repo Binding**：扩展 `workspace.json` v2 字段与 `ServerState`；实现 `POST /api/workspace/bind-repo`、`GET /api/workspace/repo-status`；自动联动 `allowed_code_roots`。
- [x] **一键项目初始化**：实现仓库静态扫描器与 `POST /api/canvases/init-from-repo`（支持“新项目引导建图”和“已有仓库导入建图”），支持可选写入 `.mcp.json` 与 `MEMCANVAS.md`。
- [x] **开发期漂移同步闭环**：实现 `POST /api/canvases/{canvas_id}/sync-drift`（确定性 SHA-256 + `git diff` + `trace_impact`），提供“一键刷新指纹”与“Architect Agent 生成审批更新提案”两种操作。
- [x] **前端入口**：在 `WorkspaceModal` / `TopBar` 加入绑定仓库、初始化项目和「漂移同步」徽章面板。
- [x] **MCP 工具升级**：在 `packages/memcanvas-mcp` 补齐 `memcanvas_memory`（读写 `MEMORY.md`）与 `memcanvas_sync_drift`（`import_capsule_id`/`compact_node_ids`/`delete_canvas` 已在 Wave 2 对齐）及单元测试，同步更新 `SKILL.md`。

> **验收标准**：使用 MemCanvas 绑定并初始化 `MemCanvas` 自身仓库；手动修改任意一个被挂载源码文件后，画布检测到 `stale` 与下游 `trace_impact`，一键完成画布同步。

---

### Phase 2：桌面端内置 `Code Mode` 编排层（5–7 天）
- [x] **后端编排底座**：
  - `packet.py`：`CodingTaskPacket` 契约打包器（编译上下文 + 强制 `system_caveat_refs` + `MEMORY.md`）；
  - `worktree.py`：`direct` 与 `git worktree` 双模式管理器，支持创建、diff 采集、托管列表与清理；
  - `adapters.py`：支持 Claude Code、Codex、Antigravity（stream-json）、DSH 与 Custom CLI，并报告各适配器的能力；
  - `runner.py`：进程生命周期管理、取消信号、事件归一化到 `RunManager` SSE 与 `agent_runs`/`agent_spans`。
- [x] **Server API 扩展**：
  - `GET /api/coding-agents`（探测本机 `claude`/`codex`/`agy`/`dsh` 可用性、路径与版本）；
  - `POST /api/canvases/{canvas_id}/coding/stream`（支持 `coding_agent`、`execution_mode`、`base_ref`、权限模式和节点焦点）；
  - `GET /api/workspace/worktrees`（列出托管 worktree）；
  - `POST /api/workspace/worktrees/{run_id}/cleanup`（清理已完成 worktree）。
- [x] **运行后漂移同步**：仓库启用自动漂移检查时，`direct` 运行结束后分析漂移。结果卡显示变更文件、受影响节点、强制注入约束，并提供 SHA-256 刷新及 Architect 审批同步入口。
- [x] **前端双模式 Copilot**：`AgentRunTab.tsx` 支持 Architect / Code 切换、CLI 和权限选择、直写 / Worktree、运行历史与托管清理。`NodeInspectorTab` 提供「用 Code Agent 实现 / 修复」节点入口。
- [x] **前端回归测试**：Vitest 覆盖仓库绑定入口、编码参数、终止结果、历史诊断、Worktree 清理、漂移同步与节点入口。
- [x] **后续适配**：Worktree 合并辅助（`GET /api/workspace/worktrees/{run_id}/merge-preview` 非破坏性 `git merge-tree` 冲突预检 + `POST .../merge` 支持 `ff-only`/`merge`/`squash` 与失败自动回滚 + 前端预览/合并 UI）与 Antigravity ACP 通道（`agy acp --stdio` JSON-RPC 2.0 传输、会话恢复、无头权限防死锁与取消清理，已通过本地真实 `agy acp` 握手实测及模拟子进程全链路回归）。
- [x] **实机验收**：已在本机使用真实 `codex`（`direct` 模式改代码 + 自动漂移检出 + SHA-256 刷新）、`agy`（`worktree` 隔离修改 + 托管列表 + 清理）及真实 `codex` 子进程 0.17s 取消回收完成端到端实测；另增强 `claude` 适配器透传 `system/api_retry` 帧。

---

### Phase 3：v1.0 生产交付闭环（4–5 天）
- [x] **设置中心**。支持服务商配置和连通性测试、Tauri 系统钥匙串同步、`MEMORY.md`、工作区技能及 Coding CLI 路径和默认策略。
- [x] **画布撤销与重做**。覆盖节点创建和语义编辑、连线增删改，以及拖动、整理和固定状态变更。节点手动归档仍沿用单独的归档流程。
- [x] **导出与迁移**。支持复制或下载包含 Mermaid 图的画布 Markdown、下载工作区 ZIP 及恢复工作区。
- [x] **独立 sidecar 构建脚本**。`scripts/build_sidecar.py` 构建可由 Tauri 打包的独立二进制。
- [x] **API 端到端旅程**。`tests/test_phase3_e2e_journey.py` 覆盖临时 Git 仓库初始化、设置、真实 Python 子进程运行、漂移检测与刷新、无警告打包、导出及 ZIP 恢复。设置中心和画布历史另有 Vitest 回归测试。
- [x] **桌面安装验收**。已打包 `MemCanvas.app`（31.04 MiB）与 `MemCanvas_0.1.0_aarch64.dmg`（25.08 MiB，内置 21 MB 轻量独立 sidecar），从挂载的 `.dmg` 复制至彻底剥离 `.venv`/`uv`/Homebrew PATH 的隔离目录完成冷启动、256-bit Bearer 鉴权（未授权 401）、干净目录建库及 `SIGTERM`/`SIGKILL` 双场景 0.37s 零孤儿退出验收。
- [x] **浏览器 Playwright 回归**。已在 `apps/desktop` 接入 `@playwright/test`（[playwright.config.ts](../apps/desktop/playwright.config.ts)、[smoke.spec.ts](../apps/desktop/e2e/smoke.spec.ts)），在真实 Chrome 连接真实 `memcanvas-server` 连续 3 次跑通绑仓初始化、Undo/Redo、设置中心记忆/技能/导出备份、漂移刷新与 `Code Mode` 流式执行。

> **验收标准**：在无 Python 开发环境的干净目录启动打包后的桌面 App，通过界面完成 API Key 配置、绑定仓库、初始化画布、执行 Code Mode 任务、同步漂移并导出备份，全流程零命令行介入。

---

### Phase 4：v1.1 能力深化（已完成）
- [x] **语义级上下文编译**：`ContextCompiler` 支持可选注入 `TextEmbedder` / `FastEmbedder` 批量语义评分与语义 `ExpansionHint`（无词面重叠时仍能命中胶囊，缺失本地权重时优雅降级纯词法），并支持小图直出自适应阈值（`small_graph_direct_threshold`）与 `/compile` `enable_semantic` 开关。
- [x] **真正的多模态视觉输入**：扩展 `ChatMessage.images`（`ImageAttachmentInput`），适配 OpenAI `image_url`、Anthropic `base64` 与 Gemini `inlineData` 三种视觉载荷；`RunManager.start_run` 自动从当前焦点/固定节点安全采集 `artifacts/` 下光栅图像附件传递给 `AsyncAgentRuntime`。
- [x] **原生模型协议与科研阅读体验**：`ProviderGateway` 新增 `AnthropicProvider`（原生 `/v1/messages` + 静态前缀/工具显式 Prompt Caching）与 `GeminiProvider`（原生 `generateContent`/`streamGenerateContent` + `x-goog-api-key` 鉴权 + `thoughtSignature` 保留）及设置中心协议选择器；服务端新增受鉴权与根目录约束的 `/api/corpus/documents/{doc_id}/file`；前端接入 `KaTeX` 行内/块级公式渲染（[MarkdownView.tsx](../apps/desktop/src/features/inspector/MarkdownView.tsx)）与 `PDF.js` 原文页码渲染/命中统计（[PdfProvenanceViewer.tsx](../apps/desktop/src/features/inspector/PdfProvenanceViewer.tsx)）。
- [x] **轻量级代码符号与调用影响联动**：新增零额外依赖确定性符号与导入图谱分析器（[code_symbols.py](../packages/memcanvas-core/src/memcanvas/engine/code_symbols.py)，支持 Python AST 与 TS/JS/Rust/Go 声明及相对/模块导入反向影响追踪）、`GET /api/workspace/code-symbols` 接口及 `NodeInspectorTab` 源码附件符号/调用方检视面板。

---

## 6. 关键工程风险与缓解策略

| 风险项 | 潜在影响 | 缓解设计 |
| :--- | :--- | :--- |
| **外部 Coding CLI 版本/输出格式差异**（尤其 `dsh` / `agy` 迭代快） | JSON 流解析失效导致 UI 丢失步骤轨迹 | 每个 Adapter 提供“结构化事件解析 + 纯文本行降级兜底”，并内置针对真实样例输出的回归 fixture 测试；`agy` 长期优先对接标准 `acp` 协议。 |
| **Code Mode 子进程变成孤儿进程或锁死 Git 目录** | 取消任务或关闭 App 后后台仍在改代码 | 启动子进程放入独立进程组（POSIX `start_new_session=True`），取消/退出时 `SIGTERM → 超时 SIGKILL` 清理整个进程组。 |
| **Worktree 堆积占用磁盘** | 多次 `worktree` 运行后残留大量分支与副本 | 在 `workspace.json` 与 `agent_runs` 中登记所有由 MemCanvas 创建的 worktree 路径，提供 UI 列表管理与一键清理；只允许清理位于 `<workspace_dir>/worktrees/` 下的目录。 |
| **外部 Agent 忽略画布契约或改动超出预期** | 破坏架构红线 | 通过 `CodingTaskPacket` 显式注入 `system_caveat_refs`；跑后自动触发 `sync_drift` + `trace_impact`，将越界或漂移变更直接高亮交给人类审阅后再同步进画布。 |
| **多进程并发写 SQLite 触发锁冲突** | MCP 与 Server 同时写入报错 | 统一保持 WAL 模式 + `busy_timeout = 5000` + 乐观锁 `expected_rev`，并在写入冲突时向上返回结构化 `409 RevisionConflict` 提示重试。 |

---

## 7. v2.0「Less is More」通用极简产品蓝图（Aligned Target）

在完成 Phase 0–4 后，桌面端进一步收口为**通用「快速理清项目」的思考与记忆画布**，核心原则为**聚焦 5 根不可替代支柱、场景能力按需浮现、产品与论文研究同仓解耦**：

1. **统一「打开项目」与 60 秒理清结构**：合并导入/新建/打开/绑定为单一入口，同时支持空构思、任意本地文档/资料夹与代码仓库；停用生产首启 Demo 播种；自动以「左侧架构层级（自顶向下）+ 右侧决策与依据」呈现项目结构。
2. **极简 4+4 概念模型（底层全兼容）**：默认只突出 `module` / `decision` / `evidence` / `capsule` 与 `depends_on` / `supports` / `qualifies` / `contradicts`，代码、图片、HTML 原型与链接收作节点附件；保留零 LLM 确定性 Contract Linter 与 `trace_impact`。
3. **统一搜索 + 不中断 AI 协作**：保留本地项目/画布搜索（`Cmd+K` 与全局树平滑定位视口）及轻量外部资料/GitHub 检索；移除 arXiv 专有入库、独立文献语料面板与内置 PDF.js/KaTeX 重包；Architect 工具集从 26 收敛至 ~11 个正交原语；切画布不取消运行、修复节点保存串台与 Sidecar 断线自愈。
4. **代码场景按需浮现（不绑仓隐身，绑仓轻编排闭环）**：仅当绑定代码仓库时显示轻编排 Code Mode（一键注入契约与红线调用本机 `claude`/`codex`/`agy`，移除重型 Git Worktree 合并器）与完整漂移同步（切回窗口限频检出、`base..head` 覆盖、`code_symbols` 联动 `trace_impact`、哈希确认防误签）。
5. **精简持久生态 + 科研同仓隔离**：保留 `MEMORY.md`、一键导出 Markdown/ZIP 与桌面安装包内置开箱 `memcanvas-mcp`（原子写入）；移除自定义 Skills 管理与 OTLP 导出 UI，设置中心收敛为 3 栏；保留 `benchmarks/`、`experiments/`、`paper/`，将 6 个学术对照后端、同步 `AgentRuntime` 与 `research` 重依赖移出默认导出与默认 `uv sync`（改为 `--group research` 按需安装）。
