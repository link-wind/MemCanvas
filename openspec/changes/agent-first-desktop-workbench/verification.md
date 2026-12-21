# 桌面工作台验收记录

**最新结果**　[协作待处理与中断恢复](#协作待处理与中断恢复)记录第 13 批的回执、交互和独立镜像。[上一批](#全页设置与本机-agent)记录整窗设置与本机 CLI。

**历史基线**　[安装版与修订包对照](#安装版与修订包对照)补齐了第 1.3 项。常规冷启动到可输入的 P95 从 1538.8 ms 降至 1351.7 ms。下文按实施顺序保留各阶段的样本和当时的未测项。

## M0 / M1 工作区和入口

M1 保留旧三页入口。首次普通启动沿用画布，选中侧栏 Bot 主页后按项目恢复该页，每次重开从上次 Bot 主对话开始。显式会话、画布节点、文件和差异跳转优先，离开主页可从侧栏返回。回退时在旧页退出即可。到 M5 才能替换旧规格的首屏约定并一起归档，当前不归档。

[旧库回归用例](../../../tests/test_bot_home.py) 在临时 Git 仓库生成两个同名计划、独立和受管会话、工作树、已采纳及待审记忆。关闭后逐文件 SHA-256 比对副本，重开副本读取画布、计划、会话、文件及工作树清单，复查源库未改写。工作树只读核对，未在副本中提交或合并。另测空目录和无仓库状态。首次运行使用加入 Bot 表之前的代码。清单、构建产物依赖和实测值见 [原始记录](evidence/baseline.json)。

项目内的 workspace_id 随库持久化，客户端另以连接代次、路径、画布隔离迟到事件。Bot 用 ID，主会话绑定画布。旧计划来源键是 (canvas_id, plan, plan_id)，独立会话需明确关联才以 session 和 session_id 建任务。示例中两个 Review 分别对应 plan_f48c… 与 plan_fc42…，编号不同。前者版本取 frozen_rev，节点 b 的第 1、2 次尝试以 (plan_id, b, attempt) 区分，每次单独关联 run_id、session_id 和可选 checkout_id。待办以 run_id 加 question_id 或 approval_id 定位。名称、目录和数组位置均不用于识别任务。

## 旧版基线

同机 macOS，npm test 155 例，npm run build -- --manifest，Python 的 concurrent_sessions、orchestration、phase1_repo_and_drift、phase4_acp 和 phase2_coding_orchestrator 共 75 例通过。另跑上述副本回归。旧版 Dialog 用 showModal、Esc 和焦点归还，SelectMenu 挂到最近 dialog，Disclosure 保留原生键盘语义，ToastStack 由 store 驱动 Sonner。入口直接依赖 React、图标、Markdown、Flow，ELK 和 layout-fetched 是动态入口，但打开初始画布已实际请求。

安装包内 memcanvas-sidecar 独立冷进程，--dev --port 0，临时 HOME 和工作区、本地不可达 provider，Chrome 1440 × 900 加载旧工作区生产构建。i=0 为首次建库，握手 306 ms，画布出现后 ⌘K 输入成功 485 ms。后 20 次握手中位 291.5 ms、P95 325 ms，输入中位 399 ms、P95 483 ms。RSS 为 ps 的 KiB。这个输入时间是浏览器代理测量，未重装应用，未测 Gatekeeper 或原生 WKWebView 首次输入。双流另用源码引擎和两个本地子进程，旧会话页 20 次 Playwright 按键往返、JS 堆和引擎 RSS 见 dual，ws 为连接数，sse 为累计事件请求数，包含重连。未调用付费模型。

## M1 适配器核查（接入 App Server 前）

| 来源 | 输出与工作目录 | 权限和交互 |
| --- | --- | --- |
| 内置 | 按步骤和增量回传，画布上下文 | 由工具集限制权限，提问和审批进 inbox |
| Codex CLI 0.177.4 | exec JSON，仓库或受管树 | read-only 请求对应沙箱参数，ask 不能视为桌面逐次审批 |
| Claude Code 2.1.317 | stream-json，仓库或受管树 | plan/default/acceptEdits，plan 不作文件系统硬隔离承诺 |
| ACP | 适配器声明支持才可选，session/new 传 cwd | 无头权限请求按适配器策略拒绝或执行，不转发为内置问答 |

核对 CLI 版本、适配器和离线协议用例，未联网实跑外部模型。所有视图只读跟随运行，未支持中途终端插话。停止请求以引擎回执和终态为准，重连仅恢复现有事件或记录，退出后不重发。能力不满足时禁用，外部权限不升档。

## M1 联调结果

2026-12-20 在本机使用 Vite 生产构建、Chrome、源码引擎和临时工作区复测。前端 33 个文件的 159 例、后端所选 116 例、桌面端到端 5 例均通过。Ruff 检查本次涉及的 Python 文件通过。测试没有接触用户项目数据，没有替换安装包。

- [工作台端到端用例](../../../apps/desktop/e2e/bot-home.spec.ts) 在 1440 × 900 和 1024 × 680 各跑一次。[本地测试引擎](../../../apps/desktop/e2e/fixtures/bot_server.py) 使用生产的会话存储、运行管理、待办、HTTP 和事件通道。两个 Python 子进程独立运行，模型提供方和输出逻辑由测试替身提供。A 持续输出，B 等待回答。测试通过引擎接口启动两次运行，未测试真实模型规划或消耗模型额度。
- ⌘/Ctrl + K 在工作台打开侧栏并聚焦搜索。端到端用例验证 Ctrl + K、按编号搜索、按负责人和待回复状态筛选、右栏待办前置，以及普通菜单和弹窗内菜单的挂载位置。[任务状态测试](../../../apps/desktop/src/features/bots/deskModel.test.ts) 覆盖同一计划同时需要回复、重试与验收的场景，每个筛选项都能找到该任务，列表只显示一次。已取消计划和其他画布的节点不参加待验收统计。
- 右栏点击 B 任务可以聚焦原问题。Shift + F10 进入 Bot 菜单并打开分屏，调整分隔条后只答复 B。首次刷新前两个运行各请求一次事件流，B 只收到一次答复。Esc 返回后焦点、展开记录和主对话草稿保留，再次并排时两侧草稿各自恢复。浏览器断网、恢复并刷新后，只找到原来的两个运行，B 的问题没有重新出现，A 可以独立停止。
- 另测输入法组合期回车、引用搜索无结果及取消、切换 Bot、明暗主题、原生 dialog 内二级菜单与焦点归还。界面复核结论为 `ship`，复核的三项修复均为 `resolved`。从顶栏进入分屏再返回时焦点归还原按钮。从分屏创建独立会话会打开新增标签。收起左栏并聚焦右侧时，首个可见分栏保留 76 px，最后一项由 Chrome 加载 macOS 样式验证，原生窗口仍待实测。
- [后端用例](../../../tests/test_bot_home.py) 覆盖同名记录、重开、重试身份、跨会话答复与切换保护。`POST /api/canvases/{canvas_id}/bot-home` 按画布读写归属并分页返回时间线。切项目先通过 `GET /api/workspace/activity` 列出受影响的任务，客户端另计草稿。选择留在当前项目时保留运行。确认后若新增运行，服务端拒绝按过期清单切换。
- [旧版回归](../../../apps/desktop/e2e/smoke.spec.ts) 三条路径均通过，覆盖仓库画布、设置、漂移与编码运行，普通文件夹和附件预览，主题、分栏、菜单与快捷键。

### 首屏和双会话采样

[新版样本和构建清单](evidence/m1.json) 中 `dual` 为工作台采样，`scroll` 为独立滚动试验，`manifest` 为生产构建清单。重开 Bot 主页直至输入框出现，两种窗口都请求了 8 个 JS 文件，均未请求 Flow、ELK、CanvasBoard、RepoPage 或 RightInspector。只有显式指定的模块进入手工分包，避免共享的 with-selector 将 Flow 带入入口。Vite 仍提示异步 ELK 包约 1.44 MB，会话 store 同时有静态与动态引用，后者不会单独拆包。

| 窗口 | 单键中位数 | P95 | 浏览器 JS 堆（字节） | 引擎 RSS（KiB） |
| --- | ---: | ---: | ---: | ---: |
| 1440 × 900 | 3.80 ms | 5.99 ms | 24,407,392 | 92,768 |
| 1024 × 680 | 3.79 ms | 4.90 ms | 24,783,613 | 92,752 |

每个窗口在 A 输出、B 等待时向 A 草稿连续输入 20 次，记录 Playwright 查找输入框并发送单个字符的往返时间。P95 取升序第 19 项。堆和 RSS 取输入后单次快照。旧版显示一个会话且两个进程持续输出，工作负载不同。这些数值不能推算帧延迟、常驻内存上限或相对提速。

### 滚动方案

在独立 React 双列文本试验中对比当前锚点算法和 `@shadcn/react@0.3.1` 的 Message Scroller。每栏分别加载 80 行和 5,000 行，定位 A 中间消息、前插 40 行、隐藏再返回、双列更新 8 次。四组的阅读位置变化均为 0 px。两列共万行时，对应 JS 堆快照为 11,242,234 和 22,448,488 字节。每轮等待两个动画帧，约 33 ms 的采样间隔含等待时间。此处仅用简化文本，完整 Markdown 长会话仍需单独压测。保留现有滚动与尺寸监听，未将试验库或虚拟列表加入应用依赖。

### 复测与边界

在仓库根目录准备好 Python 虚拟环境和桌面依赖后运行下列命令。设置 `MC_CAPTURES` 为已存在的临时目录即可保留工作台截图和每个宽度的原始采样。

```sh
.venv/bin/python -m pytest -o addopts= -q \
  tests/test_{bot_home,concurrent_sessions,orchestration,phase1_repo_and_drift,phase4_acp,phase2_coding_orchestrator,phase0_production_hardening}.py \
  tests/test_{server_api,async_runtime_and_runs,phase4_server_integration,server_streaming_and_hitl,server_capsule_previews}.py
cd apps/desktop
npm test
npm run build -- --manifest
npm run test:e2e
```

Python 的 Starlette TestClient 有一条 httpx 弃用警告。本轮没有运行全部 Python 测试。M0 的 1.3 仍缺全新安装和原生首次输入样本。M1 保留原有手工分工，Bot 职责为说明文字，文件和节点引用以文本插入。协调者起草依赖、用户确认后并行派工属于 M2。

---

## M2–M5 完整交付与发布验收记录（2026-12-20）

### 分层验收矩阵

| 类别 | 范围与文件 | 结果 | 真实性说明 |
| --- | --- | --- | --- |
| 服务端全量测试 | `.venv/bin/python -m pytest -q`（含 `test_m2_coordination.py`、`test_m3a_worktree_review.py`、`test_m3b_memory_cycle.py`、`test_m4_full_collaboration.py`、`test_m5_migration_and_rollback.py` 及全部存量用例） | **383 项通过，0 失败** | 真实 SQLite、临时 Git 仓库、真实受管 worktree、本地子进程 CLI（`MEMCANVAS_CODEX_BIN` / `MEMCANVAS_CUSTOM_CODING_CMD`）、真实 MCP Server；外部付费模型由脚本替身替代 |
| 桌面端 TypeScript & 单测 | `apps/desktop`: `npx tsc --noEmit && npm test`（36 个测试文件，含 `TaskPlanWorkbench.test.tsx`、`WorktreeReview.test.tsx`、`ProjectMemoryPanel.test.tsx`、`App.test.tsx`、`useRepoStore.test.ts`） | **166 项通过，0 失败** | jsdom 隔离组件与状态测试；2,000 行离线差异阅读器基准测试耗时 367 ms |
| 桌面端生产构建 | `apps/desktop`: `npm run build -- --manifest` | **通过** | 验证 Bot 主页初始仅加载 8 个 JS 分包，`vendor-flow`、`vendor-elk`、`CanvasBoard`、`RepoPage`、`RightInspector` 均为懒加载 |
| 浏览器端到端验收 | `apps/desktop`: `npm run test:e2e`（`bot-home.spec.ts` 1440 & 1024、`m2-coordination.spec.ts`、`smoke.spec.ts` 三条含非 Git 文件夹与深浅色/分栏/快捷键） | **6 项通过，0 失败** | 真实 FastAPI 引擎 + 生产 Vite 构建 + Chrome；默认入口直达 Bot 主页，工作流覆盖非 Git 目录降级与旧画布回退 |
| Rust 桌面壳测试 | `apps/desktop/src-tauri`: `cargo test` | **5 项通过，0 失败** | 真实 Rust 单元测试（sidecar 握手、重启回收、外部 URL 校验、工作区重开） |
| OpenSpec 严格校验 | `openspec validate agent-first-desktop-workbench --strict` & `three-page-agent-workbench` | **通过** | 已在 `three-page-workbench-shell/spec.md` 记录 v0.4 默认入口替代说明 |
| 依赖与许可审计 | 根目录 [NOTICE](../../../NOTICE) | **完成** | 核对全部前端 npm、Python、Rust 直接运行时依赖版本与开源许可 |

### M5 实测性能与边界（[原始样本](evidence/m5.json)）

- **冷启动握手**（5 次独立隔离工作区，源码 `memcanvas-server`）：中位数 **304.4 ms**（样本 `[365.4, 304.4, 297.2, 307.9, 292.1]` ms）。
- **Bot 主页首屏可交互**（Chrome 无头加载生产 `dist`）：中位数 **845.8 ms**；初始仅请求 **8 个 JS 文件**，未提前加载画布/ELK/Git 模块。
- **双流并发输入延迟**（A 持续流式输出、B 待答复，各 20 次按键往返）：
  - `1440 × 900`：中位数 **3.95 ms**，P95 **6.27 ms**，JS 堆 **28.7 MB**，引擎 RSS **105,328 KiB**。
  - `1024 × 680`：中位数 **3.97 ms**，P95 **5.29 ms**，JS 堆 **16.0 MB**，引擎 RSS **105,408 KiB**。
- **125% 缩放与减少动画（`prefers-reduced-motion: reduce`）**：横向溢出 **0 px**。

### M5 迁移、备份恢复与降级演练（Task 7.2）

- [test_m5_migration_and_rollback.py](../../../tests/test_m5_migration_and_rollback.py) 在隔离副本中从不含 M1–M4 表且含旧 `execution_checkouts ON DELETE CASCADE` 的旧库增量升级至 v0.4，重开并逐项核对旧画布、节点、边、快照、旧计划、会话及受管工作树，确认删除旧运行记录不再级联删除工作树。
- 演练中发现并修复了一个真实备份恢复缺陷：`export_backup.py` 原 `_validate_database()` 拒绝一切 SQLite 触发器，导致包含 M1 合法触发器 `workbench_run` / `workbench_event` 的备份包无法恢复。现改为严格白名单比对上述两条规范触发器，同时继续拒绝任何未知触发器或视图，19 项备份/恢复与迁移测试全部通过。
- 验证存在未结活动运行或协调尝试时，覆盖恢复/直接降级接口 `POST /api/workspace/restore` (`overwrite_current=true`) 返回 **409 (`active_runs_block_downgrade`)**，待活动运行结算后方可恢复。
- 验证 `checkout_lease_v1` 迁移未完成时跨运行复用工作树返回 **409 (`migration_required`)**。

### 默认入口切换与可回退机制（Task 7.4）

- 新建或无历史偏好的工作区现默认进入 **Bot 主页**（`useWorkspaceStore` `readDefaultEntryPage()` 默认 `"bots"`）。
- 在「设置 → 导出与高级 → 默认启动入口」提供可逆切换（`mc:defaultEntry`：Bot 主页 / 记忆画布回退），各工作区仍独立记忆上次停留页（`mc:page:<dir>`），显式画布节点/会话/文件深链始终优先。
- 已复测普通打开、旧画布与文件深链、非 Git 普通文件夹（无 Git 报错和 Git 控件）及不支持只读/写模式的适配器能力拦截。

### 上述离线验收的限制

- **M0 Task 1.3 仍未勾选。** 没有重新安装或替换本机应用。首次安装 Gatekeeper 耗时与原生 macOS WKWebView 首次可输入时间仍待测。此前 M2–M5 的自动验收使用本地模型替身和子进程脚本。下文单列真实模型的补测。

## Magpie 与 Codex 补测（2026-12-20）

### 真实 DeepSeek 分工

源码引擎通过 FastAPI TestClient 接收任务，调用本机 Magpie 的 `workbuddy/deepseek-v4.1-flash`。测试用临时空画布、非 Git 工作区和两组模拟数据，未向模型提供用户项目。确认与逐项验收由测试脚本模拟。详见[脱敏样本与执行时序](evidence/magpie-deepseek.json)。

1. 第一次起草因模型将 `expected_handoff` 返回为单段文字而失败。现在只有模型响应中的输入说明、验收标准和预期交付允许将单段文字转成一项列表。人工草案、依赖、权限与步数仍严格校验。第二次起草用时约 5.76 秒，生成 A、B 并行且 C 依赖两者的分工。此时运行数为零。
2. 模型在交付要求里预填了答案。测试脚本在确认前删除这些答案，从公共目标移除样本，每项限制为只读一步。重复确认同一版本只有一份确认记录。
3. A、B 首次流式请求均返回 HTTP 502。对同一本机模型目录，使用系统代理返回 502，直连返回 200。现在模型发现、同步和流式请求对 `localhost`、`127.0.0.1`、`::1` 直连，外部地址保留原代理设置。
4. 重开临时工作区并恢复计划，只重试 A、B。两项执行时间重叠，分别得到 290、430。只验收 A 时 C 仍在排队。验收 B 后 C 只启动一次，上下文含两份已验收结果，不含答案 720。C 返回 720，任务完成。共五次尝试，保留两次失败记录，没有创建工作树。
5. 单独的模型探测收到 `echo_status` 和正确的参数，验证了工具调用格式。未执行外部工具，未用真实模型修改、提交或合并代码。上述时间是单次观测值。

### 调用前核对与兼容性

- 起草界面优先沿用主会话中仍在当前提供商目录的内置模型。没有匹配项时，Magpie 目录中若有本次实测的 Flash 模型就优先展示。其他情况优先展示支持工具的模型。目录不可用时可手填。切换草案提供商不会修改全局设置。
- `POST /api/tasks/{id}/drafts/preview-context` 和 `.../generate` 要求提供非空 `model`。生成请求还须传入预览返回的 `context_digest`。任务、版本、草案状态、模型、授权资料或基线变化导致摘要不符时返回 409。客户端应重新核对。预览中的本机地址只代表网关位置，网关可能将内容转发到外部服务。
- 起草调用不传工具。模型生成的内置分工继承核对过的路由，用户可修改后保存并重新确认。调度按确认的模型解析，不做模糊替换。切换到 Codex 时清除原提供商和模型，默认只读。起草失败保留已有分工并阻止确认，直到重新生成或手工保存通过校验。

### Codex App Server 接入与实测

Bot 主页选择 Codex CLI，协议默认使用 App Server。选「询问」可在收件箱处理 Codex 发出的审批。只读模式拒绝额外写入权限。独立运行可补充指令，已确认计划的子任务仍按原分工执行。显式切换到 `exec` 保留非交互调用。接入参考 [OpenAI App Server 协议](https://developers.openai.com/codex/app-server/)、[T3 Code 的 Codex 会话实现](https://github.com/pingdotgg/t3code/blob/b2b43bef7344/apps/server/src/provider/Layers/CodexSessionRuntime.ts) 和 [Orca 的工作目录与进程隔离说明](https://orca.dev/docs/agents/codex)。

[真实 CLI 离线检查](../../../scripts/check_codex_offline.py) 分别通过源码引擎和独立打包的引擎运行。两者都使用本机 Codex CLI 0.177.4、空白 Git 仓库、临时 HOME 和 CODEX_HOME，以及仅监听回环地址的模拟 Responses 服务。每次执行五轮、七次本地模型请求。测试没有调用线上推理或访问用户仓库。

1. 前两轮走 `exec --json` 和 `exec resume`。重启引擎后第三轮走默认 App Server，核对同一个 MemCanvas 会话和 Codex 线程。模型收到的上下文依次包含第 1 轮、第 1–2 轮和第 1–3 轮的标记。
2. 第四轮新会话没有前一线程的标记。模拟模型请求写入 `example.txt`，引擎收到 Codex 审批，脚本拒绝，核对工具返回拒绝且文件未生成。随后 Codex 发出选择题，回答按题目标识回到工具调用。普通模式提问使用该版本 CLI 的实验开关 `features.default_mode_request_user_input`，只随线程传入。
3. 第五轮暂缓模型响应。向运行中的回合补充指令，收到 CLI 确认后停止，核对终态、已接收的指令和旧回合再次提交返回 409。此项验证 CLI 已接收，未验证模型如何采纳指令。
4. macOS 桌面精简 PATH 下，初版引擎未发现通过 Homebrew 安装的 CLI。修复后，打包引擎两次启动均识别出 0.177.4。查找路径只对 Codex 进程生效，保留显式配置优先级。
5. [协议回归](../../../tests/test_codex_app_server.py) 使用可控的标准输入输出替身，覆盖并行工作树使用相同请求号、停止其中一个、审批撤回、工具提前完成、变更预览、多题答复、拒绝额外权限、断线和错误不重跑。复测发现 macOS 在进程组消失过程中偶尔返回 EPERM，会遮蔽原始执行错误。现在二次检查确认进程组已消失才按清理成功处理。
6. [Bot 主页端到端](../../../apps/desktop/e2e/codex-app-server.spec.ts) 使用生产前端、隔离引擎和脚本化 CLI。核对单次批准、快捷键不误批、刷新恢复待答问题、回答和补充指令。最终只生成一次运行。

### Magpie 阶段回归（接入 App Server 前）

| 检查 | 结果 | 覆盖范围 |
| --- | --- | --- |
| Python 全量 | 389 项通过 | 默认 Magpie 指向本机不可达端口。模型目录、非流式和流式代理回归使用临时 HTTP 服务。保留 Starlette TestClient 的依赖弃用提示 |
| 桌面 Vitest | 36 个文件，167 项通过 | 模型选择、预览失效、切换执行器和保存版本 |
| TypeScript 与 Vite 生产构建 | 通过 | 保留异步 ELK 包偏大和会话 store 静态、动态并存的提示 |
| Playwright | 6 项通过 | 生产构建与隔离引擎。M2 使用脚本模型，覆盖取消后重拟、核对模型、确认前零运行、并行、重试与交接 |
| OpenSpec | 严格校验通过 | 首次安装与原生窗口测量仍单列在 1.3 |

### App Server 接入后回归（2026-12-20）

| 检查 | 结果 | 验证范围 |
| --- | --- | --- |
| Python 全量 | 401 项通过 | 包含 12 项 Codex 专项检查，保留 Starlette TestClient 的依赖弃用提示 |
| 进程退出竞态 | 90 次均保留预期错误 | 让脚本化 CLI 报错并立即退出。修复前 90 次中有 1 次原始错误丢失，修复后观测到 5 次短暂 EPERM，原始错误均正常显示 |
| 桌面 Vitest | 36 个文件，168 项通过 | 包含 Codex 默认协议与手动切换 |
| TypeScript 与 Vite 生产构建 | 通过 | 保留 ELK 异步包大小和会话 store 混合导入提示 |
| Playwright | 7 项通过 | 生产前端和隔离引擎，含 Bot 主页与 Codex 交互 |
| 独立打包引擎 | 通过 | HTTP、MCP、关闭标准输入后退出、真实 CLI 五轮离线检查 |
| OpenSpec | 严格校验通过 | 设计和本次验证记录同步更新 |

macOS 下最后一版 PyInstaller `--onedir` 临时产物首次运行时，HTTP 握手耗时 9.665 秒。当时同时进行其他测试。随后五次独立启动分别为 366、367、380、356、344 毫秒，中位数为 366 毫秒。只测了引擎就绪，未重装应用，也未测 Gatekeeper 或原生窗口首次输入。任务 1.3 仍保留。

在仓库根目录复测，不需要调用真实推理服务。

```sh
MAGPIE_BASE_URL=http://127.0.0.1:1/v1 .venv/bin/python -m pytest -q -o addopts=
.venv/bin/python scripts/check_codex_offline.py
npm --prefix apps/desktop test
npm --prefix apps/desktop run build -- --manifest
npm --prefix apps/desktop run test:e2e
openspec validate agent-first-desktop-workbench --strict
```

若要核对打包产物，在 macOS 上使用独立输出目录。测试会模拟桌面启动时的精简 PATH。

```sh
probe_dir="$(mktemp -d)"
uv run --no-sync --with pyinstaller python scripts/build_sidecar.py --onedir --smoke-test --output-dir "$probe_dir/build"
.venv/bin/python scripts/check_codex_offline.py --sidecar "$probe_dir/build/memcanvas-sidecar/memcanvas-sidecar"
```

## v0.4.1 启动体验协作验收 · 派工前基线

2026-12-20，使用当前源码建立无远端的临时 Git 副本。通过任务 API 核对上下文，再经本机 Magpie 请求 `workbuddy/deepseek-v4.1-flash`。起草耗时约 29.36 秒，未附文件内容、节点或会话历史。模型生成第 2 版只读草案，A 和 B 分别分析 Python 启动与桌面输入，C 依赖两者。第 3 版人工修订把 A 和 B 改为独立工作树中的小范围修复，权限为询问。C 只读复核已验收的交付。重开工作区后摘要一致，草案无校验错误或警告，确认前运行数和已创建工作树数均为零。

[原始样本与分工](evidence/startup-before.json)由[桌面启动测量脚本](../../../apps/desktop/e2e/measure-startup.mjs)和任务 API 采集。脚本使用独立空白 Git 仓库、一个空白画布、离线模型目录及生产前端。用无头 Chrome 打开 Bot 主页，在输入框可见、可编辑并成功聚焦后，用键盘插入中文并核对实际内容。起点为引擎进程启动。另记引擎输出 ready 的时刻。建库和一次预热不计入中位数。

| 引擎 | 对 Git 状态请求施加的延迟 | 次数 | 握手中位数 | 启动至可输入中位数 | 在 Git 首次响应前输入成功 |
| --- | --- | --- | --- | --- | --- |
| 源码 | 无 | 5 | 276 ms | 748 ms | 0/5 |
| 源码 | 1,200 ms | 3 | 281 ms | 1,974 ms | 0/3 |
| 独立打包 | 无 | 5 | 305 ms | 768 ms | 0/5 |
| 独立打包 | 1,200 ms | 3 | 303 ms | 1,990 ms | 0/3 |

每次测到两次 Git 状态请求。初次刷新列表等待仓库状态，随后选择画布再次刷新。人为延迟使首屏输入时间增加约 1.2 秒，握手时间变化很小。该实验只证明等待 Git 可以阻塞首屏，不能据此推断普通仓库一定会慢 1.2 秒。此处没有测量原生 WKWebView、钥匙串、首次安装或 Gatekeeper。

复测时先构建桌面前端。第二个命令使用源码引擎，第三个命令使用上文构建的独立引擎。两者均输出 JSON。

```sh
npm --prefix apps/desktop run build -- --manifest
node apps/desktop/e2e/measure-startup.mjs
MC_TEST_SIDECAR="$probe_dir/build/memcanvas-sidecar/memcanvas-sidecar" node apps/desktop/e2e/measure-startup.mjs
```

## 中栏标签与记忆往返

2026-12-20 · 对应[任务 8.1 至 8.3](tasks.md#8-关联标签与记忆往返)。下列截图来自桌面前端生产构建与本地 Python 服务。测试使用空白临时工作区、临时 Git 仓库和离线模型与执行器替身。所有 Git 写操作都发生在测试仓库中。

**从一条项目决策出发**　打开主对话，输入目标，点「项目记忆」，选中一条记录后点「引用到对话」。在原对话点「带引用起草分工」，检查共享范围，再创建草案并核对模型可见的材料。确认计划后才派工。验收后在「任务记忆」中逐条审阅，默认新增关联证据。点「在画布定位」可以反查任务，也可以把证据引用到下一次分工。

[选取决策](evidence/interaction/linked-map.png) · [核对草案](evidence/interaction/linked-draft.png) · [审查工作树](evidence/interaction/linked-git.png) · [写回并关联原决策](evidence/interaction/linked-evidence.png) · [处理并发修改](evidence/interaction/linked-conflict.png)

| 场景 | 本轮检查 |
| --- | --- |
| 项目与任务留在原位 | 1024 × 680 下中栏打开画布和 Git，返回后恢复输入框焦点与选区。画布再次打开时视口一致。经完整编辑器回到 Bot 主页后没有残留节点，目标和引用仍在。输入框按 Esc 不会关闭任务。 |
| 只保留窗口内的草稿 | 关闭再开新目标，目标和引用仍在。切换任务区后候选编辑仍在。切换工作树视图后保留提交说明与候选复测文字，重新打开提交操作需要重新预览。关闭应用后不恢复这些未提交文字。 |
| 记忆往返 | 对照分工实际收到的引用和当前内容。新增证据后原决策保持不变，二者均可反查同一任务且各计一次。第二个任务可读到新证据。画布 Shift 多选后点「清空」，引用栏、画布高亮及发起草案按钮同步更新。 |
| 更新原决策 | 只允许选用关联范围内可修改的决策。模拟另一位编辑者连续两次修改，两次旧确认均被拒绝，保留草稿，重新对照后才能更新。服务端另验节点 ID、附件、位置、来源、关系及旧版本保留。 |

主要用例见[浏览器协作回归](../../../apps/desktop/e2e/m2-coordination.spec.ts)、[原画布与完整编辑器](../../../apps/desktop/e2e/smoke.spec.ts)和[服务端记忆回归](../../../tests/test_m3b_memory_cycle.py)。

| 验证项 | 最终结果 |
| --- | --- |
| `npm --prefix apps/desktop run build` | TypeScript 和 Vite 构建通过。Vite 仍提示线程状态模块同时被静态和动态导入，以及 ELK 布局包超过 500 kB。 |
| `npm --prefix apps/desktop test` | 36 个文件共 171 项通过。 |
| `npm --prefix apps/desktop run test:e2e` | Chrome 共 10 项通过。覆盖 1024、1280、1440 三种窗口宽度和深浅主题。以环境变量 `MC_CAPTURES` 指定临时截图目录。 |
| 服务端定向回归 | 46 项通过，1 条警告。覆盖 Bot 主页、任务编排、工作树、项目记忆、多 Agent 协作、自动化和 Codex App Server。 |
| `openspec validate agent-first-desktop-workbench --strict` | 通过。8.1 至 8.3 已完成。 |

本轮未使用个人项目数据或在线模型，未打包、安装或发布。原生 WKWebView、真实输入法、多窗口恢复和安装版性能不在本轮浏览器验收范围。保留任务 1.3 独立测量。

## 多 Agent 任务对话

2026-12-20 · [第四批任务 9.1 至 9.4](tasks.md#9-第四批--多-agent-任务对话) · [协作规格](specs/reviewed-agent-plans/spec.md) · [实际浏览器用例](../../../apps/desktop/e2e/m2-coordination.spec.ts)

**从主对话开始**　输入目标后点「用这段话起草分工」，也可以带画布引用进入同一草案。创建目标后可手工编辑，或核对模型和可见材料后让协调 Agent 只读起草。检查第一批执行者和等待验收的下游项，点「确认并启动」才派工。主对话的纯文字完整转成目标后清空原输入框，改写过的目标和带引用的消息保留原稿。

**执行中**　从右侧分工定位对应的审批和交付。并排查看时默认显示任务、尝试与工作树，展开「派工原文与输入」可核对实际指令。点「差异与合入」进入中栏 Git 标签，点「返回协作任务」回到原任务。不同工作树的合入、人工验收和项目记忆采纳各有自己的确认步骤。

[分工与依赖](evidence/task-conversation/coord-plan.png) · [任务内审批](evidence/task-conversation/approvals.png) · [并排查看](evidence/task-conversation/coord-split.png) · [窄窗浅色](evidence/task-conversation/light-1024.png) · [Git 回跳](evidence/task-conversation/linked-git.png) · [验收完成](evidence/task-conversation/verified.png) · [主对话摘要](evidence/task-conversation/coord-home.png)

截图取自两个临时项目。主对话展示只读调研的失败重试，其余截图展示两项独立工作树修改和一次复核。测试项目分别对任务编号，截图中的提交标识均来自临时仓库。

| 验收点 | 观察结果 |
| --- | --- |
| 确认与恢复 | 取消草案后运行数为零。手工分工确认前只有主工作树。模拟服务端已确认但响应丢失，浏览器只提交一次派工，按原确认键查询一次。编辑中刷新到新修订时保留本地文字，旧内容不能覆盖新版。 |
| 重试与交接 | 只读场景中 B 失败后单独重试。先验收 B，C 仍排队。A 通过后 C 收到 A 和 B 第二次的证据。主对话按 A、B、C 排列，点 B 定位第二次尝试。旧失败保留为历史。 |
| 审批隔离 | 两个工作树分别请求相同命令。在分屏批准 B，A 仍等待，返回后 B 只等待文件审批。连续两次点击 A 的命令批准按钮，命令与文件审批合计发出四个不同请求，每个只响应一次。 |
| 定向反馈 | A 的未发送草稿不会带到 B，切回 A 仍可继续写。运行中的普通反馈如实显示未送达，待验收时显示已记录为验收反馈。普通反馈不会自动转成运行指令。 |
| 记录续读 | [单元测试](../../../apps/desktop/src/features/coordination/taskActivity.test.ts)用 247 条记录验证分页、快照之后的新消息与重复回执，拒绝项目或任务不符的页面和停滞游标。 |
| 工作树与记忆 | 两项代码修改按 A、B 顺序合入和验收。B 需要重放到新基线。核对候选工作树中的两份实际文件并记录复测后才能合入。C 复核后可逐条采纳记忆。服务端另测同名文件隔离、冲突保留和中断恢复。 |

| 验证层 | 命令与结果 |
| --- | --- |
| 生产前端 | `npm --prefix apps/desktop run build` 通过。Vite 仍提示线程状态模块混用静态与动态导入、ELK 布局包超过 500 kB。 |
| 前端单测 | `npm --prefix apps/desktop test` 共 37 个文件，177 项通过。 |
| Chrome 端到端 | 先构建，再指定已存在的截图目录 `MC_CAPTURES` 并运行 `npm --prefix apps/desktop run test:e2e`。10 项全部通过，覆盖 1024、1280 和 1440 宽度以及深浅主题。 |
| 服务端定向回归 | `.venv/bin/python -m pytest tests/test_{bot_home,m2_coordination,m3a_worktree_review,m3b_memory_cycle,m4_full_collaboration,orchestration,codex_app_server}.py -q -o addopts=''` 共 46 项通过。Starlette 的测试客户端有一条 httpx 弃用警告。 |

**验证边界**　使用本地 Python 服务、真实临时 Git 仓库和离线模型及编码执行器替身。未操作个人项目，未调用线上模型，未打包或覆盖安装版。原生 WKWebView、真实多窗口并发和安装版性能仍待独立测量。浏览器中模拟的并发更新与断线只验证对应恢复路径。遇到执行结果不明时先查原任务记录，不能以重开标签或重试代替核对。

## 统一工作台与原生验收

2026-12-20 · 第五批 · [会话目录](evidence/desktop-shell/directory.png) · [工作树差异和执行输出](evidence/desktop-shell/session-git.png) · [浅色设置](evidence/desktop-shell/settings-light.png) · [深色设置](evidence/desktop-shell/settings-dark.png) · [无画布入口](evidence/desktop-shell/empty-project.png)

### 从对话到执行记录

- 在「所有会话」按 Bot 和独立会话查找，打开会话保留左右栏。旧页面按项目恢复到目录、画布或文件标签。返回对话后再刷新不再强制打开已关闭的标签。保留「管理会话」、完整编辑器和默认入口回退。
- 加载模型服务时允许先写目标。浏览器用例延迟返回服务商列表，确认草稿保留、未自动派工。通过命令面板定位画布节点后返回原输入框。取消跨项目切换保留原草稿，明确丢弃并切换后不带入旧会话。服务端新项目会自动建主画布，另用一次空列表响应覆盖历史项目无画布的分支，再通过真实接口新建画布。
- 画布在中栏和完整编辑器之间共用同一个 React Flow 实例。首次定位等实际尺寸和节点测量就绪，避免对脱离窗口的容器执行缩放。回归检查首个节点在可见范围内，手动调整后切换页面不重置视口。
- Git 分屏复用同一运行的输出，历史查询按画布、会话、运行三项校验，错配时隐藏内容。自动刷新时保留仍然成立的预检拒绝原因。源和目标版本、未提交状态、分支、执行或候选复测状态变化时废弃原结论。服务端仍校验预期提交。

### 验证记录

| 层次 | 本次观察 |
| --- | --- |
| 前端 | `npm --prefix apps/desktop run build` 通过。Vite 仍有大分块提醒。`npm --prefix apps/desktop test` 通过 37 个文件、184 项。 |
| 浏览器 | `MC_CAPTURES=<已有空目录> npm --prefix apps/desktop run test:e2e` 通过 11 项。实际 Chrome、生产构建、本地引擎、临时 Git 仓库、可控模型与 CLI。覆盖两条执行流、审批、重连、工作树复测、记忆写回与冲突、普通目录、编辑器和跨项目导航。未调用线上模型。 |
| 引擎与桌面桥 | `.venv/bin/python -m pytest -q -o addopts='' tests/test_{bot_home,m2_coordination,m3a_worktree_review,m3b_memory_cycle,m4_full_collaboration,orchestration,codex_app_server}.py` 定向 46 项通过，Starlette 对 httpx 的弃用提醒 1 条。桌面 src-tauri 目录运行 `cargo test --offline --locked` 通过 5 项。 |

双流时在 1024 × 680 与 1440 × 900 各向一侧输入 20 次，Playwright 调用往返 P95 分别为 16.82 ms 与 9.36 ms。重连前每个运行各请求 1 次事件流。首次进入可编辑状态时各加载 10 个 JS 分块，未见画布、ELK、文件差异或右侧检查器入口。[原始记录](evidence/desktop-shell/benchmark.json) 的 `rss` 是本地引擎 RSS（KiB），`heap` 是浏览器报告的已用 JS 堆（字节）。这些样本不衡量屏幕绘制完成时间，也未覆盖双万事件、30 分钟或四窗格压力目标。

### 原生启动对照

macOS 26.6.2，Mac17,2，arm64，Tauri release，PyInstaller onedir，ad hoc 签名。对照组使用本机 14:57 构建且签名校验通过的上一份独立应用。候选组使用此次生成的 0.3.0 体验包。两组使用相同隔离 HOME、演示项目和不可达的本机模型地址。没有修改用户项目。对照组先测，保留系统缓存，不能把差值全部归因于单个改动。

| 指标 | 上次构建中位数 | 新版中位数 | 上次构建 P95 | 新版 P95 |
| --- | ---: | ---: | ---: | ---: |
| 引擎发出 ready，ms | 452.2 | 390.0 | 507.6 | 451.5 |
| 引擎首次成功读取项目，ms | 459.1 | 396.5 | 515.1 | 457.6 |
| 桌面启动至目标框可写入并读回，ms | 1309.2 | 1178.65 | 1397.9 | 1264.7 |
| 可输入时桌面主进程 RSS，KiB | 107352 | 107800 | 107648 | 108416 |

- 每组首个样本单列，后续各 20 次均新启进程，P95 取升序第 19 个。首样本两组可输入时间分别为 1528.0 和 1674.5 ms，未模拟首次下载安装。引擎两项来自独立启动包内 sidecar 的同一次测量，桌面输入来自另外启动的完整应用，不能相加或相减推算界面渲染时间。RSS 不包括 WebKit 和引擎子进程。
- 同一口径下启动至可输入的 P95 降低 9.5%，首次成功读取项目的 P95 降低 11.2%。两项均在独立构建对照的 10% 回退预算内。构建过程中 PyInstaller 目录首次独立冒烟握手为 18.141 秒，重测 0.370、0.337、0.339 秒。最终应用内引擎独立冒烟 0.360 秒并通过 HTTP、MCP 标准输入输出握手与正常关闭。暂未确认首次异常原因，不把重复启动数据当作首次安装承诺。
- 在新包中使用 macOS 辅助功能接口向「任务描述」写入中文并读回，定向给测试进程发送 ⌘,、Esc 和 ⌘⇧K，检查设置与命令面板，再用控件打开和关闭设置、展开「所有会话」、打开 Git 并返回，确认原草稿仍在。未提交任务。复测时只对自行启动的测试进程执行这些操作。
- `/Applications/MemCanvas.app` 当前未通过 `codesign --verify --deep --strict`，提示 `code has no resources but signature indicates they must be present`。本轮未启动、替换或重签该安装版。现有安装版、首次安装及 Gatekeeper 耗时仍未核验，1.3 保留未完成状态。

### 打包和复测

```sh
UV_PROJECT_ENVIRONMENT="$(mktemp -d)/env" uv run --frozen --no-group research --no-dev --with pyinstaller python scripts/build_sidecar.py --onedir --smoke-test
CI=true npm --prefix apps/desktop run tauri -- build --config src-tauri/tauri.sidecar.macos.conf.json --bundles app,dmg --ci
bundle=apps/desktop/src-tauri/target/release/bundle
codesign --verify --deep --strict "$bundle/macos/MemCanvas.app"
hdiutil verify "$bundle/dmg/MemCanvas_0.3.0_aarch64.dmg"
```

DMG 约 27.65 MiB，校验通过。只读挂载后再次验证应用签名并逐字节比对桌面和引擎两个可执行文件，均一致，已卸载镜像。签名为本地 ad hoc，未做 Apple 公证。镜像与可执行文件的 SHA-256 见[原始记录](evidence/desktop-shell/benchmark.json)。

复测脚本包含 [Python 采样器](evidence/desktop-shell/probe/sample.py) 和 [Swift 原生输入检查](evidence/desktop-shell/probe/probe.swift)。以下命令在仓库根目录执行，需先准备上一份独立应用路径 `PREVIOUS_APP`，本机需已有辅助功能访问权限。脚本会拉起应用再退出，使用全新临时目录且不给模型配置凭据。

```sh
sample_dir=$(mktemp -d)
cp openspec/changes/agent-first-desktop-workbench/evidence/desktop-shell/probe/{sample.py,probe.swift} "$sample_dir/"
swiftc "$sample_dir/probe.swift" -o "$sample_dir/probe"
.venv/bin/python "$sample_dir/sample.py" "${PREVIOUS_APP:?请指定上一份构建}" baseline
.venv/bin/python "$sample_dir/sample.py" "$bundle/macos/MemCanvas.app" candidate
.venv/bin/python "$sample_dir/sample.py" "$bundle/macos/MemCanvas.app" inspect
```

## 安装版与修订包对照

2026-12-20 · [原始记录及 SHA-256](evidence/desktop-shell/installed.json) · [原生复测脚本](evidence/desktop-shell/probe/compare.py) · [双流用例](../../../apps/desktop/e2e/dual-load.ts)

### 路径与边界

本次使用仓库内独立的 `apps/desktop/src-tauri/target/acceptance/release/bundle` 输出目录，应用位于 `macos/MemCanvas.app`，镜像位于 `dmg/MemCanvas_0.3.0_aarch64.dmg`。原先运行的 `target/release/bundle` 构建保持不变。

第 1.3 项测量使用原路径 `/Applications/MemCanvas.app` 和从本地 DMG 复制到全新临时 Applications 目录的修订版。设备为 Mac17,2，macOS 26.6.2，arm64。两版均为 0.3.0，内置 onedir 引擎。每个应用通过独立进程启动，设置隔离的 HOME 和 CFFIXED_USER_HOME，模型端点仅指向不可达的本机地址。每次只操作采样器启动的进程。没有替换安装版、退出日用进程或打开个人工作区。

旧版桌面主程序为链接器 ad hoc 签名，应用包缺失资源封签，原版整包严格检查仍失败。逐字节相同的主程序独立副本及原路径引擎的签名检查均通过。原应用保留原签名。修订版为 Tauri release、本地 ad hoc 整包签名，未做 Apple 公证。两版签名覆盖范围和默认输入位置不同，因此本次可以对比实际可用时间，无法把全部变化归因于一处代码。新包通过镜像校验、只读挂载及整包严格签名检查，镜像内应用与构建输出一致。

### 启动与输入

使用同一份旧版演示库，含三张画布和零次 Agent 运行。每轮两版各用一份副本，初始数据库 SHA-256 一致。每轮排除首次打开旧库的样本，接着两版交替先后，各采集 20 次全新进程。表内显示中位数 / P95，P95 取排序后第 19 项。保留系统缓存，不重启设备。最终复测后，两份数据库均通过 SQLite 快速检查，仍有三张画布、零次运行。

| 指标 | 现有安装版 | 最终修订包 | P95 变化 |
| --- | ---: | ---: | ---: |
| 启动到可输入，ms | 1361.05 / 1538.8 | 1205.1 / 1351.7 | −12.16% |
| 引擎发出 ready，ms | 518.4 / 618.9 | 528.85 / 610.7 | −1.32% |
| 引擎首次读取项目成功，ms | 524.65 / 624.0 | 536.85 / 617.9 | −0.98% |
| 输入时桌面主进程 RSS，KiB | 110608 / 111024 | 107784 / 108320 | −2.44% |

可输入以 macOS 辅助功能接口在 WKWebView 写入并读回中文为准。旧版测画布右侧 Agent 指令框，新版测主对话目标框。RSS 不含引擎及 WebKit 子进程。引擎指标来自单独启动包内引擎并携带临时凭据访问工作区的计时，不能与桌面耗时相加。修订包从镜像复制后，在空白用户目录首次启动到可输入为 **1978.0 ms**。首次打开旧库副本为 **1166.4 ms**。这两个值都未计入常规样本。未模拟带下载隔离属性的网络分发、Gatekeeper 初次评估或首次在这台机器上安装的完整耗时。

三轮均保留，按各轮配对的基线解释。负载不同，不跨轮计算提速。

1. 初测上次体验包，可输入 P95 为 1373.4 ms，原安装版为 1204.9 ms，回退 13.98%，超过 10% 预算。
2. 首屏修正后，可输入 P95 下降 4.04%，引擎首次请求 P95 上升 15.47%。单独交替启动两版引擎各 60 次，首次请求 P95 为 418.3 和 435.8 ms，差值 4.18%。三份体验包的引擎可执行文件哈希相同，波动原因未确认。
3. 加入阅读位置与画布状态修正后重新打包。最终配对中，输入及首次请求 P95 均在预算内。另测 ⌘,、⌘⇧K、Esc、设置、会话目录、Git 回跳和原草稿保留。包内引擎 HTTP、MCP 握手和标准输入关闭后退出均通过。

### 交互与负载

工作台在连接引擎时预加载主页，复用连接检查返回的项目资料。画布详情、检查和快照继续后台读取。模型与画布同时延迟时仍可写入目标。打开画布能看见进度，失败可原位重试。切换画布或引擎后的迟到响应不会覆盖当前选择。

首屏模块按 Chrome 实际请求记录，并核对文件名存在于对应桌面主程序。旧版沿用[旧版浏览器基线](evidence/baseline.json)，包含 React Flow 与 ELK。修订版打开主对话未请求 React Flow、ELK、画布、差异页和检查器入口。该记录不代表 WKWebView 的网络抓包。

分屏压测使用临时目录、真实 FastAPI 运行管理、SSE、两个本地子进程与可控模型替身。每档各产生两路 10000 条带编号的文本增量，核对顺序、提问收件人、两条终态与草稿隔离。修复前左侧上翻位置从 137 跳到 194871 px。修复后按可见区域和内容尺寸更新跟随状态，隐藏窗格不重置阅读位置。左侧在聚焦与恢复后仍为 137 px，右侧继续跟随，每个运行只建立一次事件流。


| 窗口 | 聚焦与恢复 P95 | 输入 P95 | JS 堆 MiB | 引擎 RSS MiB |
| --- | ---: | ---: | ---: | ---: |
| 1024 × 680 | 53.31 ms | 42.95 ms | 28.02 → 27.45 | 95.13 → 96.97 |
| 1440 × 900 | 47.74 ms | 53.62 ms | 23.67 → 23.37 | 95.25 → 97.05 |

每档各测 100 次切换和 100 次输入。计时包含 Playwright 键盘操作、两帧 `requestAnimationFrame` 等待和可见性或输入值读取。四项 P95 均低于 150 ms。此口径不测物理键盘至屏幕的硬件延迟。内存取开始输出前和两路全部到齐、结束信号发出前的快照，未强制回收。原始记录另含切换完成时及结束后的数值。本轮无法据此判断 30 分钟长会话或四窗格压力下的内存表现。

### 可复测范围

- TypeScript 和生产构建通过，Vite 仍提示 ELK 大分块。前端单测 37 个文件共 185 项通过。Chrome 生产构建回归开启双流负载，11 项通过，包括从画布带回引用、两条工作树审查、记忆写回及版本冲突。
- Python 定向覆盖启动、主页、编排、工作树审查、记忆、完整协作、Codex 适配和迁移回退，49 项通过。Starlette 测试客户端有一条关于 httpx 的弃用提醒。未重跑全量 Python，未使用付费模型。
- 本机独立输出的 DMG SHA-256 为 `bb217a6d18c02e4f9c78a9b200516dfcd8cf6bd80e559d2c9f4b84a455967215`。本轮使用已经备好的 arm64 onedir 引擎。复测时选择新的构建目录，避免覆盖已打开的包。

```sh
cd apps/desktop
CI=true CARGO_TARGET_DIR="$(mktemp -d)" npm run tauri -- build --config src-tauri/tauri.sidecar.macos.conf.json --bundles app,dmg --ci
MC_CAPTURES="$(mktemp -d)" MC_DUAL_LOAD=1 npm run test:e2e -- --trace off
cd ../..
```

原生采样需要已授权的 macOS 辅助功能环境，旧版需有画布 Agent 指令框。将新应用从本地只读挂载的镜像复制到全新的临时目录，设置 `CANDIDATE_APP` 指向该副本，不要预先运行。脚本在采样目录内生成隔离演示库并逐份复制。复测命令每次独立生成初始库，本报告三轮比较通过 `measure` 复用同一份冻结初始库。

```sh
sample_dir=$(mktemp -d)
cp openspec/changes/agent-first-desktop-workbench/evidence/desktop-shell/probe/{sample.py,probe.swift,compare.py} "$sample_dir/"
swiftc "$sample_dir/probe.swift" -o "$sample_dir/probe"
.venv/bin/python "$sample_dir/compare.py" /Applications/MemCanvas.app "${CANDIDATE_APP:?请指向从镜像复制的全新独立副本}"
.venv/bin/python "$sample_dir/compare.py" /Applications/MemCanvas.app "$CANDIDATE_APP" --engines-only
```

## 画布与工作台设置

2026-12-20 · 本次应用包版本仍为 0.3.0，下面的界面属于 v0.4 工作台规划。第五批记录中的「导出与高级」现已拆分，启动入口移到「常规」。

| 操作 | 预期结果 | 实测界面 |
| --- | --- | --- |
| 从对话点击「项目记忆」，展开「目录」，按类型或标题定位节点 | 在中栏移动和编辑节点，右侧能切换节点、Agent 和上下文。诊断和 Git 漂移检查可原位打开 | [最小窗口 · 深色](evidence/unified/canvas-1024.png) · [宽屏 · 浅色](evidence/unified/canvas-1440.png) |
| 切换画布，再点「返回对话」 | 回到原画布的对话并聚焦输入框。原草稿不变，只允许引用原画布的节点 | [中栏操作区](evidence/unified/canvas-1440.png) |
| 按 ⌘, 进入设置 | 应用组管理常规、模型和快捷键。当前项目组管理编码工具、项目记忆、导出与备份。更改默认入口不打断当前操作 | [常规 · 深色](evidence/unified/settings-dark.png) · [常规 · 浅色](evidence/unified/preferences-wide.png) |
| 搜索 Codex、API 或 MEMORY.md，方向键选择，回车定位 | 聚焦路径、密钥或记忆编辑框。只查设置项，不检索字段值。⌘F 回到搜索，Esc 先清空再关闭 | [搜索「画布」](evidence/unified/preferences-search.png) |

### 参考和取舍

[Orca 的设置参考](https://orca.dev/docs/settings)介绍了分类面板、快捷键搜索、从功能入口定位设置、主题和语言。MemCanvas 采用其中与日常操作直接相关的部分。点击 Bot「连接」中的服务商可直接配置对应端点，点击编码工具可定位到可执行文件路径。表单在同一设置窗口内切换保留，关闭后放弃未保存内容。恢复备份的覆盖选择每次离开该页即重置。

后续可优先评估两项。其一是为任务等待审批、等待回复和执行结束分别设置提醒，点击后回到相应任务。其二是让各 Bot 继承项目默认模型与编码工具，并显示覆盖来源。两项均未在本批实现。

### 本次验证

- 生产构建通过。Vite 仍提示按需加载的 ELK 文件超过 500 kB。Vitest 37 个文件共 188 项通过。Playwright 在本机 Chrome 运行 13 条用例，全部通过。包括最小窗口、浅深主题、项目记忆引用与写回、跨图草稿、诊断、代码漂移、侧栏折叠和设置搜索。
- 后端相关回归 34 项通过，覆盖设置、导出备份、Bot 主页、记忆循环及任务编排。使用隔离项目和本地测试执行器。没有调用付费模型，未跑全量 Python 测试。
- 在 WKWebView 复现过空搜索框吞掉 Esc 的问题。调整搜索输入和分级退出后，从只读挂载镜像复制应用，用全新的临时主目录、演示库和离线配置复测。macOS 辅助功能验证 ⌘,、输入搜索词、两次 Esc、⌘⇧K、会话目录、Git、画布两侧面板、进出设置和回到中文草稿。浏览器截图与原生操作分别验证。未测其他操作系统的原生安装包。
- Apple Silicon 的应用和包内引擎都为 arm64。镜像通过 hdiutil 校验，挂载副本和构建目录中的两个可执行文件逐字节相同，codesign 深度严格验证通过。本机构建使用临时签名，没有 Apple 公证。原安装版未替换。镜像 SHA-256 为 `6bedcf3136234bfba0613da412c000774c6745b448f5c2938e2811360af9ae52`。

### 复测命令

在仓库根目录执行。原生部分需要 macOS 辅助功能权限，CANDIDATE_APP 指向从镜像复制的应用副本。探针只操作自己启动的进程。

```sh
(cd apps/desktop && npm run build && npm test && npm run test:e2e -- --trace off)
.venv/bin/python -m pytest -q -o addopts='' tests/test_phase3_settings_export_backup.py tests/test_bot_home.py tests/test_m3b_memory_cycle.py tests/test_m2_coordination.py

sample_dir=$(mktemp -d)
cp openspec/changes/agent-first-desktop-workbench/evidence/desktop-shell/probe/{sample.py,probe.swift} "$sample_dir/"
swiftc "$sample_dir/probe.swift" -o "$sample_dir/probe"
MC_CHECK_BOT_CANVAS=1 .venv/bin/python "$sample_dir/sample.py" "${CANDIDATE_APP:?请指定镜像副本}" inspect
```

## 全页设置与本机 Agent

2026-12-20 · 仍使用 0.3.0 应用版本号。此处更新第 11 批的设置和模型入口。历史记录中的模型网关、Magpie、弹窗和计时数据只描述当时的版本。

[Orca 源码对照](../../../docs/orca-source-review.md) · [深色 1024 × 680](evidence/cli-settings/accounts-dark.png) · [浅色 1440 × 900](evidence/cli-settings/accounts-light.png) · [项目 Agent 配置](evidence/cli-settings/local-agents.png)

在 Bot 主页按 ⌘, 或走「连接 → AI 提供商账户」。左侧搜索设置项，右侧搜索当前设备的提供商和账户。模拟器中的邮箱和用量仅为测试数据。退出设置后回到原对话或画布。已指定 CLI 的项目和会话保留选择，新项目默认 Codex。旧提供商配置不需要删除。CLI 可能使用联网模型，起草前检查授权资料，草案确认前不派工。

### 验证结果

- 桌面生产构建和 TypeScript 检查通过。Vitest 限制为两个工作进程后 37 组、186 项通过。最初的并发运行中，启动页面和大文件差异两项超时，未放宽断言或超时时间。Vite 仍有大块资源和动态导入提示。
- Playwright 13 项通过，使用真实本地引擎、临时项目与脚本化的 CLI。覆盖无弹窗设置、Esc 清空和返回、路径定位、登录和用量筛选、对话审批和追问、分工确认和重试、Git 工作树复核、画布引用与记忆采纳。
- Python 定向 110 项通过，包含 [本机 CLI](../../../tests/test_local_cli_agents.py)、编排、工作树、记忆、Codex App Server、旧配置与历史兼容。Starlette 提示测试客户端依赖将弃用。未执行全量 Python 套件。
- 本机真实 Codex 使用空白目录和文件凭据模式，账户查询返回未登录。已登录身份、额度和两个 CLI 的起草输出使用脚本模拟。未读取用户的真实账户、使用订阅额度或执行真实模型推理。未验证多账户切换。
- 独立引擎通过 HTTP、MCP 标准输入输出握手和 EOF 退出。安装镜像校验通过，镜像中的应用副本通过 macOS 本地签名验证，内置引擎与构建目录逐字节相同。旧配置故意写成无效 TOML 后，镜像副本仍能报告模拟的 Codex 已登录和缺失的 Claude CLI，返回不可缓存，忽略未允许字段。
- [原生探针](evidence/desktop-shell/probe/probe.swift) 只操作从镜像复制并使用临时 HOME 的应用。通过 ⌘,、设置搜索焦点、两次 Esc、⌘⇧K、会话目录、Git、画布详情和草稿返回。该次应用到可输入耗时 1365.8 ms。
- 两个工作台变更均通过 OpenSpec 严格校验。新账户查询、CLI 起草、专门回归和 CLI 测试程序通过 Ruff。其余工作区文件仍有既存长行格式问题。

### 启动复测与构建边界

独立引擎首次打包冒烟握手为 10.987 秒，同一产物随后两次为 0.498 和 0.389 秒，首次异常原因尚未确认。将最终 DMG 只读挂载后复制应用，在另一临时 HOME 下测量其内置引擎。自启动到收到 ready 共六次，依次为 876.0、389.0、333.0、345.0、355.8、336.3 ms。首次单列，后五次中位数 345.0 ms。与旧版大样本 P95 口径不同。

产物目录为 `apps/desktop/src-tauri/target/agents/release/bundle`。Apple Silicon 本地签名，未公证，未覆盖系统安装版。DMG 的 SHA-256 为 `5ee2304d6817d7ec47c189c32b2573e653af933f300ba68d045daf7622afd250`。

## 协作待处理与中断恢复

2026-12-20 · 工作台第 13 批。对照 [Orca 协调者和执行者的通知分工](../../../docs/orca-source-review.md)。保留用户先审核分工和依赖再启动的约束。

[1024 宽主对话](evidence/attention/home1024.png) · [相同命令的两个审批](evidence/attention/pending-approvals.png) · [执行结束后的人工作答](evidence/attention/human-decision.png) · [找回原派工](evidence/attention/dispatch-recovered.png)

### 行为和复现

- 当前 Bot 的「等你处理」只列未解决的提问、审批和决策。左侧计数、右侧来源、任务对话和分屏读取同一收件箱。按运行与交互标识去重，显式任务归属优先于会话关联。已淘汰的尝试和普通交付不占提醒。标题和任务目录对齐待决策、待回复、待审批、失败、中断、待验收等状态。
- 在两个隔离工作树同时请求相同 Git 命令。从待处理点选 B，键盘焦点到 B 的原审批。在分屏批准 B，A 保留原请求。两项各有一次命令审批、一次文件审批。双击后的请求总数仍为四个，标识各不相同。
- 在 A 已完成执行时提出人工决策，B 等待验收，C 等待依赖。仅 A 产生一个待处理，B 计入待验收。双击决策按钮并丢弃服务器成功响应。客户端只读查询收件箱，原请求消失时同步清除入口，不冒充获得了更具体的成功回执。核实失败时提供「核实结果」，不自动重发答案。
- 对已确认的草案丢弃实际提交回执，再丢弃第一次查询响应。重载工作台，重新打开该任务，通过同一标识找回原计划。测试断言一次确认 POST 和两次回执 GET。图中的 B 失败来自有意注入的首次执行失败，后续定点重试 B，保留 A，待两项验收后 C 才启动。
- 只有服务器明确报告原确认记录不存在时才重新允许人工确认仍然有效的草案。结果未知期间不能再次派发。重连只刷新任务与查询记录。恢复标识按工作区、画布和任务隔离，储存内容不含目标、命令或审批正文。持久存储不可用时只能在当前窗口生命周期内保留标识。

- 在[分屏审批](evidence/attention/coord-split.png)后继续验收工作树变更。另一个用例从项目画布引用「启动约定」，核对实际交付给执行者的输入。人工验收后编辑并采纳候选，检查原节点内容未变、新增证据与原节点相连，再从新草案引用[已写回的证据](evidence/attention/linked-evidence.png)。并发修改用例检查了用户编辑保留和重新审阅。

### 交付边界

- 生产构建、TypeScript 和 38 组 191 项前端单测通过。Playwright 13 项端到端测试全部通过，包含 1024 和 1440 宽度的主对话、分屏审批、丢失回执、工作树审查与记忆引用。可查阅[端到端场景](../../../apps/desktop/e2e/m2-coordination.spec.ts)、[派工回执单测](../../../apps/desktop/src/features/coordination/useDispatchReceipt.test.ts)与[收件箱单测](../../../apps/desktop/src/stores/useAgentThreadsStore.test.ts)。
- 后端定向运行协作、Bot 主页、Codex App Server、工作树和项目记忆等 34 项通过。测试使用临时项目、脚本化 CLI 和本机引擎，无真实模型调用。Vite 提示大块资源和动态导入，Python 测试有一条 Starlette 弃用提示。
- 复用上一批未改动的引擎，重新构建 Apple Silicon 应用。校验 DMG 校验和与本地签名，从只读镜像复制到临时目录后验签，再核对包内引擎与应用目录一致。使用临时 HOME 验证原生快捷键、设置搜索、两次 Esc 返回、画布与 Git 草稿恢复。独立测量内置引擎，首次握手 1171.6 ms，随后五次中位数 353.3 ms。单次到可输入 1496.0 ms，测试同时存在其他负载，不能作为跨版本性能比较。
- 产物目录为 `apps/desktop/src-tauri/target/collaboration/release/bundle`。版本号 0.3.0，未公证，未替换已安装的应用。DMG SHA-256 为 `76651e02da14076ebed871e800476ae723b7e82a038a4517869ffde6b9af3945`。
- 本轮回执恢复覆盖派工确认。Git 合入、记忆采纳仍走原有独立审查流程。没有自动同意权限、恢复任意中断进程或把失败工作自动重跑。
