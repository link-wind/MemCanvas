# MemCanvas v0.65 验收记录

2026-12-23 · macOS arm64 · `role-bots-memory-loop-v065` · Phase 1–5（1.1–5.3 全部完成）

验收对象为当前工作树（基于已归档推送的 `v0.64` 提交 `3cad0b3`），面向「比 Orca 轻 20 倍、深度融合共享项目记忆与代码漂移的个人多 CLI 工程工作台」定位，完成了 Tier 1 五大闭环引擎的工程落地与全量验收。Phase 1–4 核心实施由 **Codex (`gpt-6.3-astra / high`)** 分阶段执行、主线程逐阶段独立审计、补修与双主题目视验收；Phase 4 收尾验核、Phase 5（5 态工作事项、静默工作者回传、前台可见自动已读）、全量回归修复及隔离 macOS 打包验签/启动基准由主线程独立完成。版本号沿用仓库 `0.3.0`，`v0.65` 为本次迭代代号。未修改 `/Users/linkwind/Code/orca`、`src-tauri/` 源码、`/Applications/MemCanvas.app`、历史打包目录（`orca-chat-v064` 等）或真实用户工作区；暂未归档、提交或推送 Git。

---

## 1. 五阶段交付摘要与架构度量

### 1.1 分阶段交付清单

| 阶段 | 任务 | 核心交付 |
|---|---|---|
| **Phase 1** | 1.1–1.3 | 增量扩展 `workbench_bots`（`template_key`、`soul_markdown`、`safety_boundaries_json`、`default_skills_json`、`look_around_focus`、`look_around_enabled`、`last_patrol_at`）；新增 `coding/bot_templates.py`（协调者/缺陷排查/代码审查/重构测试 4 类本地编码模板 + 校验与 `compile_bot_persona`）与 `GET /api/bot-templates`；在 `packet.py`/`launch.py`/`execution.py` 将所属 Bot 的 `SOUL`/安全边界/只读验证 Skills 编译入任务包（全项目 Bot 共享同一项目记忆与代码漂移图谱）；新增 `coding/bot_offers.py` 安全解析 `memcanvas-bot-offer`（防重复键/超大块/密钥注入）；前端新增 `BotPersonaFields.tsx` 与 `BotOfferCard.tsx`（一键「创建并切换」与持久化「忽略」，未经用户点击绝不自动创建） |
| **Phase 2** | 2.1–2.3 | 增量建表 `bot_suggestions`；新增 `coding/look_around.py` 与 `coding/look_around_cli.py`：Layer 1 零 LLM 确定性本地传感器（代码引用漂移 `analyze_canvas_drift`、未合入已验证工作树、停滞/失败事项、归档决策候选，条件消除自动过期）；Layer 2 严格只读 CLI 巡检（宿主机掌控 Git 只读白名单快照、引用数据 JSON 栅栏隔离、禁用工具 `planner_args`、60s 超时、单 Bot 并发锁、`[[QUIET]]` 静默标记）；按 `open`/`started`（14 天）/`dismissed`（永久）精确键与 Jaccard ≥ 0.65 去重且上限 3 条；新增 `routers/look_around.py`（并挂载至 `sessions` 领域路由）与前端零占位静默建议箱 `SuggestionsCard.tsx` |
| **Phase 3** | 3.1–3.3 | 增量建表 `memory_tidy_runs`、`memory_salvage_state`、`session_ride_along`；新增 `coding/memory_ops.py`（`L<n>#<4-char-sha256>` 快照锚点、`merge`/`retire`/`demote` 逐条校验、≤ 25% 损耗上限、置顶/人工决策/模块/用户决策语句/密钥铁律保护、确定性整理候选与冲突安全事务撤销）；新增零 LLM 决策打捞 `coding/memory_salvage.py`（中英文用户决策语态扫描归档记忆与历史回合、严格隔离 `forgotten_memories`、较新条目关键词重叠 ≥ 0.50 或反转词覆盖附注、单批 ≤ 20 条）；新增 `coding/ride_along.py`（原生续接会话增量队列、仅随下一条普通消息一次性注入且严格跳过 `/` 斜杠命令、不污染用户气泡、撤回整理自动清理未投递相反通知）；新增 `routers/memory_governance.py` 及前端 `MemoryTidyDrawer.tsx`、`MemorySalvageDrawer.tsx`、`RideAlongBadge.tsx` |
| **Phase 4** | 4.1–4.3 | 新增 `coding/own_mcp_config.py`（基于 stdlib `tomllib`/`json` 只读解析 Codex/Claude/Gemini/Antigravity 用户级与项目级自有 MCP 配置名，遇坏文件安全 fail-open）；新增 `coding/host_mcp.py`（`0600` 原子加锁宿主机注册表、默认自动启用当前项目作用域 `memcanvas` 条目含 `main.py` `--mcp` 与 `--mcp-stdio` frozen sidecar 分支、零明文密钥回传与 `PrivateRoute` 脱敏 422）；新增 `coding/host_mcp_wire.py` 与 `coding/host_mcp_tracker.py`（Claude `0600` 临时 `--mcp-config` 退出自动销毁且零对话探针保持 `--strict-mcp-config` 纯净、Codex App Server 握手失败降级与 `exec` 无 argv 密钥泄露、`agy`/`gemini` ACP `mcpServers` 注入、2000 会话 LRU 投递追踪与按会话作用域变更通知）；新增 `routers/host_mcp.py`（挂载至 `system` 领域路由）、设置页 `HostMcpSettingsCard.tsx` 与会话提示 `HostMcpNotice.tsx` |
| **Phase 5** | 5.1–5.3 | 新增 `orchestration/work_items.py` 与 `features/bots/workItems.ts`（零破坏兼容既有底层表，统一投影 `working`/`waiting`/`needs_you`/`done`/`canceled` 5 态；为 `progress`/`heartbeat`/`agent_qa`/`memory_context` 标注 `coordinator_only` 静默可见性）；新增 `stores/useAttentionStore.ts` 前台可见自动已读策略（当前聚焦可见会话完成自动已读零红点、后台完成展示克制 7×7 绿点并在切入或回焦后自动清除、`needs_you` 审批/提问持续保留直至解决）；完成全量回归矩阵、6/6 棘轮、明暗双主题与 320px 窄屏目视复核，以及隔离目录 `target/role-bots-v065` macOS `.app`/`.dmg` 打包与验签基准 |

### 1.2 源码与 6 道架构棘轮度量

| 指标 | v0.64 基线 | v0.65 验收 | 说明 |
|---|---:|---:|---|
| 产品 Python 物理行（`packages/**/*.py`，排除测试） | 36,820（176 文件） | **40,795（203 文件）** | +3,975（全部新引擎按单一职责拆分，6 域路由装配不变） |
| 手写 TS / TSX 物理行（排除 `*.test.*` / `*.generated.*`） | 41,721（243 文件） | **43,969（262 文件）** | +2,248（Bot 模板/Offer、建议箱、整理/打捞、Host MCP、5 态与注意力） |
| 新增第三方依赖（npm / PyPI） | — | **0** | 零新增运行时依赖（使用 stdlib `tomllib` 与现有 Base UI） |
| `config/ratchets/max-lines.baseline` 超限豁免数 | 29 | **29** | 632 文件，0 错误，零新增超限文件 |
| `config/ratchets/frontend-boundaries.baseline` | 0 | **0** | 0 `CustomEvent` / 0 热 Map 整表订阅 |
| `config/ratchets/ui-design.baseline` 硬编码 `#hex` | 0（0 文件） | **0（0 文件）** | 保持清零 |
| 允许私有 `.css` 文件数 | 6 | **6** | 零新增私有 CSS 文件 |
| `check_package_boundaries.py` 违规数 | 0 | **0（203 文件）** | 零研究依赖泄漏 |
| OpenAPI 与桌面 TS 契约漂移 | 0 | **0** | 全量新契约 100% 同步 |
| HTML 入口静态闭包（gzip） | 237.3 KiB | **241.5 KiB** | 仅 +4.2 KiB；4 大重型模块（`RepoPage` / `TaskPlanWorkbench` / `vendor-flow` / `vendor-elk`）保持完全懒加载 |

---

## 2. 全量自动化验证与明暗双主题目视验收

| 验证项 | 结果 | 备注 |
|---|---|---|
| `openspec validate role-bots-memory-loop-v065 --strict` | **valid** | 全部 4/4 规划产物与 6 份规范有效 |
| 6/6 架构与 UI 棘轮（`--prune` 与 `--require-dist`） | **均 6/6 通过** | 632 文件、29 豁免、0 错误、0 遗留 hex、OpenAPI 零漂移 |
| Ruff 与 `git diff --check` | **全部通过** | 全部变更/新增 Python 文件 0 报错 |
| 产品后端与 MCP（`pytest -m "not research"`） | **531 passed**, 8 deselected（3m55s） | 含 Phase 1–5 全部新增测试及 v0.5 零损迁移哈希校验、6 域路由装配校验 |
| 研究组（`pytest -m research`） | **102 passed**, 531 deselected（52.62s） | 零回归 |
| 干净无研究依赖临时 venv（36 包） | **61 passed**（27.35s） | 零研究依赖泄漏 |
| 前端 Vitest（`npm test`） | **57 文件，324 passed**（8.47s） | 含 `BotOfferCard`、`SuggestionsCard`、`MemoryGovernance`、`HostMcpSettingsCard`、`useAttentionStore` |
| 前端生产构建（`npm run build`） | **通过**（6.34s） | `tsc -b` + Vite 生产打包 |
| 全量 Playwright E2E（`npx playwright test`） | **49/49 passed**（3.0m） | `1440×900` / `1024×680` / `320×680` 明暗双主题全场景 **0 px 横向溢出**，汇总 98 张截图于 `/tmp/mcv065-all-shots/` |

### 目视复核要点（深浅双主题逐屏确认）
1. **Phase 1（`/tmp/mcv065-p1-shots/`）**：模板预填弹窗、编辑持久化、对话内 `BotOfferCard`（隐藏原始 JSON 块、创建并切换、持久化忽略）均层次克制、零溢出。
2. **Phase 2（`/tmp/mcv065-p2-shots/`）**：代码漂移触发的 `SuggestionsCard` 在右栏与双栏空态安静呈现，开始处理填入草稿不误发，条件消除后零高度静默。
3. **Phase 3（`/tmp/mcv065-p3-shots/`）**：整理预览（显示 ≤ 25% 损耗配额与合并详情）、应用与撤销、决策打捞（含琥珀色「可能已被后续结论替代」标签）及对话流默认收起的 `已随行同步 N 条项目变更` 标签均清晰自然。
4. **Phase 4（`/tmp/mcv065-p4-shots/`）**：设置页「宿主机 MCP 服务」卡片与既有 `SettingsGroup` 视觉完全一致，`memcanvas` 开关、`Codex 自有配置优先` 徽标与 `2 项密钥已设置` 零明文展示均验证无误。
5. **Phase 5（`/tmp/mcv065-p5-shots/`）**：右栏 5 态工作事项分组清晰，前台 Bot 回合完成零红点闪烁，后台 Bot 完成显示克制 7×7px 绿点、切入即消，320px 窄屏 0 px 横向溢出。

---

## 3. 隔离 macOS 打包、验签与冷热启动基准

构建与产物完全隔离于 `/Users/linkwind/Code/MemCanvas/apps/desktop/src-tauri/target/role-bots-v065/release/bundle`（搭配临时目录新构建并通过 HTTP + `--mcp` 冒烟的 `--onedir` sidecar，构建后自动清理临时目录），`git status -s apps/desktop/src-tauri` 为空，未触碰系统已安装应用或历史打包目录。

| 产物 | 体积 | SHA-256 |
|---|---:|---|
| `macos/MemCanvas.app`（内容树摘要） | **50.81 MiB** | `2f5f2695f3de4a75707a43830a0c2c50f65450c6a08408d4dfe84de9da636427` |
| `dmg/MemCanvas_0.3.0_aarch64.dmg` | **27.70 MiB** | `baa86db36b16d6a3faf72a1c47193faadcb5434e3ab61e6ac9603c5da3125566` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-desktop` | — | `88b6587906a58a9f00a448eb4bbd60d761aae1fc7534af8a96695ad6f8e9f77a` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-sidecar` | — | `d57641478abe2fad0d61afea2fca014d8594aaab9eb1ea7af430411c532fe5ee` |

- **签名、镜像一致性与内置 MCP 冒烟**：原 `.app` 与只读挂载 DMG 后 `ditto` 拷贝副本均通过 `codesign --verify --deep --strict --verbose=2`（`valid on disk` / `satisfies its Designated Requirement`，本地 ad hoc 签名，未公证）；`hdiutil verify` 通过；原包与镜像副本树哈希逐字节全等；DMG 副本内 `memcanvas-sidecar --mcp --profile slim` 实测返回全部 5 个核心 MCP 工具（`memcanvas_overview`, `memcanvas_compile`, `memcanvas_mutate`, `memcanvas_expand`, `memcanvas_sync_drift`）。
- **内置引擎冷/热启动采样**（DMG 副本 6 次独立全新进程，隔离临时 `HOME` / `CFFIXED_USER_HOME` / `MEMCANVAS_MODEL_CACHE_PATH` / `MEMCANVAS_MCP_REGISTRY_PATH` 与随机 Bearer Token）：

| 耗时（ms，自进程启动计时） | 首次冷启动 | 热 1 | 热 2 | 热 3 | 热 4 | 热 5 | 热启动中位数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `stdout ready` | **996.6** | 542.5 | 524.2 | 511.0 | 514.1 | 504.7 | **514.1** |
| 5 接口全握手（`/api/health` + `/api/workspace` + `/api/coding-agents/catalog` + `/api/bot-templates` + `/api/mcp-servers`） | **1,138.7** | 666.3 | 662.9 | 621.6 | 637.4 | 613.6 | **637.4** |

6/6 全部 5 项接口返回 HTTP 200，关闭 stdin 后 6/6 以退出码 `0` 干净退出。

---

## 4. Antigravity (`agy`) ACP 与非 Git 文件夹热修复验

- **修复内容**：
  1. `coding/dialects/acp_options.py` + `acp.py` + `packet.py`：在 `session/new` / `session/load` 后同步发送 `session/set_mode`（`read-only → plan`、`ask → default`、`auto → auto`）；在 `session/new`（遵循 Orca `#53195` 不在 `session/load` 重复）注入模式感知的 `_meta.antigravity.systemPrompt.append` 宿主机约束与回合内只读指令；记录只读静默拦截并在 Agent 无后续文本提前返回 `end_turn` 时抛出明确报错（附工具失败详情），杜绝空回复误报「已完成」。
  2. `coding/dialects/antigravity.py`：仅 `read-only` 传入 `--sandbox`，`ask` / `auto` 与 Orca 一致不叠加 `--sandbox`，消除交互审批后的 macOS Seatbelt 二次重试提示。
  3. `runtime/launch.py` + `ThreadComposer.tsx` + `ComposerEnvBar.tsx`：已绑定的真实本地非 Git 文件夹允许在 `direct` 模式下切换 `read-only` / `ask` / `auto` 并展示路径复制栏（未绑定虚拟工作区仍锁定 `read-only`，`worktree` 仍限定 Git 仓库）。
  4. `features/chat/toolSummary.ts`：识别 Antigravity ACP 的 `CommandLine` / `Path` / `File ...` / `... on Web`，自然语言汇总为 `读取了 N 个文件 · 运行了 cmd · 搜索了网页`。
- **实测与回归**：
  - 本机真实 `agy 1.6.2` + `MemCanvas` 服务端在空非 Git 目录复测原问题（`read-only`）：7/7 工具成功，输出 **9,004 字** 完整方案。
  - 本机真实 `agy 1.6.2` + `MemCanvas` 服务端在空非 Git 目录测试 `ask` 模式单次审批：`APPROVED=1`，13.8s 完成 `echo ready > init.txt` 写入。
  - 回归：后端非研究全量 **535 passed**（含 `test_phase4_acp.py` 20/20 与 `test_v064_phase3.py` 4/4）、Vitest **57 文件 325 passed**、Playwright E2E **11/11 passed**、Ruff 与 6/6 架构棘轮全绿。
