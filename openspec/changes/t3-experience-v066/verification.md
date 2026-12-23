# MemCanvas v0.66 验收记录

2026-12-24 · macOS arm64 · `t3-experience-v066` · Phase 1–5（1.1–5.3 全部完成）

验收对象为当前工作树（基于已归档推送的 `v0.65` 提交 `25679fe`），在保持 Tauri v2 + Python/FastAPI + SQLite ~50 MiB 轻量底座及 6 道架构棘轮全绿的前提下，吸收 T3 Code 的核心工程精华，完成了多账号 Provider 实例隔离、零 LLM 确定性跨 CLI 上下文交接与 `memcanvas_thread_read`、隐藏引用 Git 回合检查点与三不变量原子回滚、60fps 流式渲染隔离与增量 Shiki、以及阅读工程学与零打断输入体验五大阶段改造。

Phase 1–5 核心实施由 **Codex (`gpt-6.3-astra / high`)** 分阶段顺序执行，主线程逐阶段进行独立代码审查、实测缺陷补修（本机真实 `agy 1.6.2` 隔离标志修复、Tiptap v3 `mountedView` 挂载防护、500ms 停止防误触精准触发）、明暗双主题 72 张实景截图目视验收、全量回归测试与隔离 macOS 打包验签/启动基准。版本号沿用仓库 `0.3.0`，`v0.66` 为本次迭代代号。未修改 `/Users/linkwind/Code/t3code`、`/Users/linkwind/Code/orca`、用户既有图标改动、`src-tauri/` 源码、`/Applications/MemCanvas.app` 或真实用户工作区；暂未归档、提交或推送 Git，等待用户实机试用隔离安装包确认。

---

## 1. 五阶段交付摘要与架构度量

### 1.1 分阶段交付清单

| 阶段 | 任务 | 核心交付 |
|---|---|---|
| **Phase 1** | 1.1–1.3 | 新增多账号实例注册表与环境隔离（`coding/instances.py`、`coding/provider_login.py`、增量 SQLite 列 `agent_sessions.provider_instance_id`，默认实例 ID 与驱动 ID 一致向后兼容）：Codex Shadow `CODEX_HOME` 共享 `sessions`/`sqlite`/`skills`/`worktrees`/`logs` + `CODEX_SQLITE_HOME`、隔离 `auth.json`/`models_cache*.json` 支持同会话无缝热切账号；Antigravity `0o700` SHA-256 隔离目录（`agy acp` 专用 `--gemini-dir`/`--app-data-dir antigravity-acp`，非 ACP 子命令经 `agy_cli_env` 隔离 `HOME` 符号链接，适配实机 `agy 1.6.2`、`BROWSER` OAuth URL 捕获与 `agy usage` 配额探测）；Claude `CLAUDE_CONFIG_DIR` 隔离；协议硬化（Codex `granular` 自动审批 + 显式 `collaborationMode`、Antigravity 沙箱化 `fs/read_text_file` 越界与体积防护 + `geminiPromptUsage` 上下文统计）；`/api/coding-agents/instances*` 挂载于 `routers/system.py`（保持 6 域路由不变）；桌面设置页 `AgentAccounts.tsx` / `InstanceActions.tsx` 与底部 `ModelEffortSwitcher.tsx` 支持多账号新建、改名、OAuth 登录与会话内热切 |
| **Phase 2** | 2.1–2.3 | 升级 `external_session` 存储为 `{thread_id, last_seen_run_id, last_seen_rowid, retired_by_compaction, provider_instance_id}`（兼容旧字符串），彻底修复 `A → B → A` 过期原生线程失忆；支持 `/clear` 上下文屏障（`context_cleared_after_rowid` / `reset_context`）、失败/中断未回答附件自动结转及上下文溢出单次自动新线程重试；新增零 LLM 确定性交接引擎 `coding/context_handoff.py`（动态窗口预算 16k tokens / 64 KiB 上限、7 级优先级打包、2 KiB 命令尾截断、`agy` `/\u2060` 零宽斜杠转义、两阶段 `pending → injected\|inline` 投递与 Codex `thread/inject_items` `-32601` 优雅降级）；在 `memcanvas-mcp` 的 `full`（11 工具）与 `slim`（6 工具）双 profile 中统一暴露 `memcanvas_thread_read`（`memcanvas/storage/transcript.py` + `memcanvas_mcp/thread_read.py`，30 KiB UTF-16 代理对与组合音标安全分页回读）；前端落地 `HandoffRow.tsx` 待交接预告、已提交系统分割线、同 CLI 轻量提示与 `/clear` 横幅 |
| **Phase 3** | 3.1–3.3 | 统一硬化 Git 子进程安全参数（`coding/checkout.py`：`safe.bareRepository=explicit`、`gc.auto=0`、`maintenance.auto=false`、`core.fsmonitor=false`、`GIT_CEILING_DIRECTORIES`）；新增零污染隐藏引用回合检查点（`coding/checkpoints.py`：`refs/memcanvas/checkpoints/<scope>/ordinal/<n>`，使用独立临时 `GIT_INDEX_FILE` 拍摄回合前/后完整工作区快照而不触动用户分支与暂存区）；升级 `coding/worktree_cleanup.py` 为原子 `.removing-*` 同级暂存清理（最后删除 `.git`）；升级 `POST /api/agent/sessions/{session_id}/rewind`（含 `GET /rewind-preview`）严守三项原子回滚不变量（工作树/分支/活跃回合/并发 Git 锁校验、先校验并准备对话回滚再动磁盘、强制 `refs/memcanvas/pre-rewind/<id>` + `.git/index` 备份并由 `ExitStack` 护航至 SQLite 提交完毕、异常自动恢复）；前端升级 `RewindDialog.tsx` 双模式确认弹窗并回填原提示词与有效附件 |
| **Phase 4** | 4.1–4.3 | 新增按回合隔离的流式 Zustand 存储 `useStreamingTextStore.ts`（`useLiveStream` 自动卸载已完成回合订阅，实测连续 20 次流式 delta 对历史消息 **0 次重渲染**）；升级 `MarkdownView.tsx` 与 `markdownBlocks.ts` 实现块级拆分渲染且流结束后保持拆块（不丢失文本选区、代码块 DOM 与折行状态）、allowlist CSS `@starting-style` 600ms 一次性块淡入、动态懒加载离线增量 Shiki 高亮（`shikiHighlighter.ts`，`shiki/core` + JS 正则引擎，代码块出现后才加载、零 CDN）、逐块折行切换、双击行内代码全选及 Mermaid 可折叠源码视图；新增零渲染 DOM 计时器 `domTimer.ts`（`subscribeElapsed` + `IntersectionObserver` 离屏暂停动画）、真实协议启动阶段事件 `coding.phase`、完成回合自动折叠工作日志（`已用时 Xs >`）与单例 `SharedTooltipProvider.tsx`；评估 React Compiler 增加 `+18,989 B` gzip 首屏体积后主动放弃并移除 `babel-plugin-react-compiler` 依赖 |
| **Phase 5** | 5.1–5.3 | 阅读工程学与静默导航：发送后用户消息顶对齐（`anchoredEndSpace` 自动平滑释放）、`40px` 滞后跟随与 `150ms` 防抖回底胶囊、`MessageRail.tsx` 零渲染双 DOM 鱼眼小地图（`dataset.inView` + 选区穿透）、原生 `CSS.highlights` `Cmd/Ctrl+F` 会话内搜索（`ThreadFindBar.tsx` + `beforematch` 自动展开）、长用户气泡 `mask-image` 自动渐隐折叠（`≥22rem → 11rem`）；零打断输入与交互防护：`1500ms` 审批/提问打字保护、输入框直接键入拒绝附言、`500ms` 停止按钮落点防误触（精确限定发送转停止或主按钮点击窗口）、提问 `1–9`/`Opt+1–9` 快捷键（`200ms` 自动前进 + 被顶替自定义回答回收入草稿并支持 Undo）、队列虚线气泡在主 TipTap `PromptEditor` 原地编辑、全局 Type-to-Focus、16 会话 LRU `EditorState` 缓存、`15s` 空闲常亮光标、`DraftActions` 草稿暂存与 API Key 粘贴内存态密钥警示；完成全量回归矩阵、6/6 棘轮、明暗双主题目视复核与隔离 macOS 打包验签基准 |

### 1.2 源码与 6 道架构棘轮度量

| 指标 | v0.65 基线 | v0.66 验收 | 说明 |
|---|---:|---:|---|
| 产品 Python 物理行（`packages/**/*.py`，排除测试） | 40,795（203 文件） | **42,587（217 文件）** | +1,792（全部按职责拆分，6 域路由装配不变） |
| 手写 TS / TSX 物理行（排除 `*.test.*` / `*.generated.*`） | 43,969（262 文件） | **45,485（282 文件）** | +1,516（多账号、交接、双模式回滚、流隔离/Shiki、阅读/零打断输入） |
| 新增第三方依赖（npm / PyPI） | 0 / 0 | **`shiki@^4.4.3` / 0** | `shiki` 严格位于动态 `import("./shikiHighlighter")` 懒加载分包，零 CDN，零新增 PyPI 依赖 |
| `config/ratchets/max-lines.baseline` 超限豁免数 | 29 | **28（-1）** | 678 文件，0 错误，净减少 1 个历史超限文件 |
| `config/ratchets/frontend-boundaries.baseline` | 0 | **0** | 0 `CustomEvent` / 0 热 Map 整表订阅 |
| `config/ratchets/ui-design.baseline` 硬编码 `#hex` | 0（0 文件） | **0（0 文件）** | 保持清零 |
| 允许私有 `.css` 文件数 | 6 | **6** | 零新增私有 CSS 文件 |
| `check_package_boundaries.py` 违规数 | 0 | **0（217 文件）** | 零研究依赖泄漏 |
| OpenAPI 与桌面 TS 契约漂移 | 0 | **0** | 全量新契约 100% 同步 |
| HTML 入口静态闭包（gzip） | 241.5 KiB | **239.4 KiB（`245,169 B`）** | 入口主包 `index-CnOlWGP6.js` `164,004 B` gzip；4 大重型模块（`RepoPage` / `TaskPlanWorkbench` / `vendor-flow` / `vendor-elk`）与 Shiki 语法分包全部保持懒加载隔离 |

---

## 2. 全量自动化验证、编排方审计补修与明暗双主题目视验收

### 2.1 全量自动化测试矩阵

| 验证项 | 结果 | 备注 |
|---|---|---|
| `openspec validate t3-experience-v066 --strict` | **valid** | 全部 4/4 规划产物与 6 份 delta specs 通过严格校验 |
| 6/6 架构与 UI 棘轮（`scripts/ratchets/run_all.py --prune --require-dist`） | **6/6 通过** | 678 文件、28 豁免、0 错误、0 遗留 hex、OpenAPI 零漂移、首屏 239.4 KiB gzip |
| Ruff 与 `git diff --check` | **全部通过** | 全部 66 个变更/新增 Python 文件与 5 个更新测试文件 0 报错 |
| 产品后端与 MCP（`pytest -m "not research"`） | **573/573 passed** | 全量运行 572 通过 + 1 项与 Cargo 并行导致的超时抖动测试（`test_c0_multi_cli_catalog.py`，16/16，14.91s）独立复跑全绿 |
| 研究组（`pytest -m research`） | **102/102 passed** | 零回归 |
| 干净无研究依赖临时 venv（35 包） | **85/85 passed** | `test_v066_phase1_accounts` / `phase2_handoff` / `phase3_checkpoints` / `test_mcp_server` / `test_r2_architecture` 全绿，零研究依赖泄漏 |
| 前端 Vitest（`npm --prefix apps/desktop test`） | **60 文件，351/351 passed** | 含 `streamingV066`、`readingV066`、`guardsV066`、`phase4` 等全部单元与交互测试 |
| 前端生产构建（`npm --prefix apps/desktop run build`） | **通过**（7.18s） | `tsc -b` + Vite 生产打包（3,174 模块） |
| 全量 Playwright E2E（`npx playwright test`） | **56/56 passed** | 全量 53 通过 + 修复 2 处前端回归后 `bot-home.spec.ts` 与 `smoke.spec.ts` 5/5 复验全绿；72 张双主题截图覆盖 `1440×900` / `1024×680` / `320×680`，全场景 **0 px 横向溢出** |

### 2.2 编排方独立审计拦截与补修记录
1. **实机 `agy 1.6.2` 隔离参数修正（Phase 1）**：实测确认 `--gemini-dir` / `--app-data-dir` 仅被 `agy acp` 接受，非 ACP 子命令（`login`、`usage`、`models`）会报错；补修为仅在 `AntigravityAdapter.build_acp_command` 传递 `profile_args`，非 ACP 子命令统一通过 `agy_cli_env` 将 `HOME` 指向隔离 `.cli-home`（符号链接至 `<profile>/antigravity-acp`），同时消除父进程 `GEMINI_HOME` 污染。
2. **Tiptap v3 `editor.view.dom` 未挂载异常修复（Phase 5.3）**：`smoke.spec.ts` 捕获到 React 19 下 Tiptap v3 在 `<EditorContent>` 尚未挂载前读取 `editor.view.dom` 抛错触发 `ErrorBoundary`；通过 `mountedView(editor)` 守卫与 `editor.on("mount", ...)` 彻底消除。
3. **500ms 停止防误触窗口精准化（Phase 5.3）**：将 `ComposerPrimaryButton.tsx` 的 500ms 落点保护严格收窄至「发送态转停止态」或「主按钮刚完成发送/排队/引导点击」，避免用户键盘清空草稿后主动点击「停止」被误拦截。

### 2.3 明暗双主题目视复核要点（72 张实景截图，0 px 横向溢出）
1. **Phase 1（`/tmp/mcv066-p1-shots/`，8 张）**：设置页多账号列表/配额/登录交互与底部模型切换器实例切换在 1440 与 320 窄屏明暗主题下均清晰无遮挡。
2. **Phase 2（`/tmp/mcv066-p2-shots/`，12 张）**：跨 CLI 待交接预告条、已提交系统分割线、同 CLI 模型切换轻量提示与 `/clear` 横幅层级克制。
3. **Phase 3（`/tmp/mcv066-p3-shots/`，12 张）**：双模式回滚弹窗可还原态、工作树/HEAD 变化禁用态（明确原因说明）与草稿/附件回填清晰完整。
4. **Phase 4（`/tmp/mcv066-p4-shots/`，16 张）**：真实协议启动阶段标签、流式分块增量 Shiki 高亮与折行切换、完成后自动折叠工作日志与展开视图视觉沉稳。
5. **Phase 5（`/tmp/mcv066-p5-shots/`，24 张）**：`Cmd+F` 搜索栏与鱼眼小地图、长消息渐隐折叠与展开、队列虚线卡在主编辑器内修改、草稿暂存条与密钥粘贴警示均层次分明、零溢出。

---

## 3. 隔离 macOS 打包、验签与冷热启动基准

构建与产物完全隔离于 `/Users/linkwind/Code/MemCanvas/apps/desktop/src-tauri/target/t3-experience-v066/release/bundle`（搭配临时目录新构建的 `--onedir` sidecar，构建并验证完成后已清理所有 `/tmp/mcv066-*` 打包临时目录），`git status -s apps/desktop/src-tauri` 仅保留用户既有图标修改（0 Rust/Tauri 源码改动），未触碰 `/Applications/MemCanvas.app` 或历史打包目录。

| 产物 | 体积 | SHA-256 |
|---|---:|---|
| `macos/MemCanvas.app`（内容树摘要） | **50.63 MiB** | `28d31eaaecee501c2e9f1f75884e3777f92f9ab544b1e159d5f09c9e3af8eba2` |
| `dmg/MemCanvas_0.3.0_aarch64.dmg` | **27.12 MiB** | `daa6429522f7c170861440f49494c50ad435732859c5eb63ab80618e5f1aaf85` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-desktop` | — | `0d985f01085db3c1c199e6b219cb069604f8869166baef7a1119fabc1ab9b2a0` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-sidecar` | — | `6ace18f425813b0c99bcacd360a49b9812154b9cf3933de285ca7081c6c2dd77` |

- **签名、镜像一致性与内置 MCP 冒烟**：原 `.app` 与只读挂载 DMG 后 `ditto` 拷贝副本均通过 `codesign --verify --deep --strict --verbose=2`（`valid on disk` / `satisfies its Designated Requirement`，本地 ad hoc 签名，未公证）；`hdiutil verify` 通过；原包与镜像副本树哈希逐字节全等（`dmg_parity: true`）；DMG 副本内 `memcanvas-sidecar --mcp --profile slim` 实测返回全部 **6** 个核心 MCP 工具（`memcanvas_compile`、`memcanvas_expand`、`memcanvas_mutate`、`memcanvas_overview`、`memcanvas_sync_drift`、`memcanvas_thread_read`）。
- **内置引擎冷/热启动采样**（DMG 副本 6 次独立全新进程，隔离临时 `HOME` / `CFFIXED_USER_HOME` / `MEMCANVAS_CONFIG_DIR` / `MEMCANVAS_MODEL_CACHE_PATH` / `MEMCANVAS_MCP_REGISTRY_PATH` 与随机 Bearer Token）：

| 耗时（ms，自进程启动计时） | 首次冷启动 | 热 1 | 热 2 | 热 3 | 热 4 | 热 5 | 热启动中位数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `stdout ready` | **619.9** | 587.6 | 567.9 | 695.7 | 612.9 | 614.4 | **612.9** |
| 6 接口全握手（`/api/health` + `/api/workspace` + `/api/coding-agents/catalog` + `/api/coding-agents/instances` + `/api/bot-templates` + `/api/mcp-servers`） | **784.6** | 734.5 | 714.7 | 870.4 | 765.6 | 767.1 | **765.6** |

6/6 全部 6 项接口返回 HTTP 200，关闭 stdin 后 6/6 以退出码 `0` 干净退出。
