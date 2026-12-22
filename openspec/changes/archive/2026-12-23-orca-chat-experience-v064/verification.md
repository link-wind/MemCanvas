# MemCanvas v0.64 验收记录

2026-12-22 · macOS arm64 · `orca-chat-experience-v064` · Phase 1–5（1.1–5.3 全部完成）

验收对象为当前工作树（基于已归档推送的 v0.63 提交 `44f9ce7`），对标 Orca 原生对话系统对 MemCanvas 底部对话框、富文本输入生态与对话消息流进行了全链路重塑。Phase 1–4 工程实施由 **Codex (`gpt-6.3-astra / high`)** 分阶段执行、主线程逐阶段独立审查与实拍目视验收；Phase 5 最终回归、全场景双主题目视复核、隔离 macOS 打包与验签/启动基准由主线程独立收官完成。版本号沿用仓库 `0.3.0`，`v0.64` 为本次迭代代号。未修改 `/Users/linkwind/Code/orca`、`src-tauri/` 源码、`/Applications/MemCanvas.app`、历史打包目录（`t3-composer-v062` / `model-catalog-v063`）或真实用户工作区；未归档、提交或推送 Git。

---

## 1. 五阶段交付范围与架构度量

### 1.1 分阶段交付摘要

| 阶段 | 任务 | 核心交付 |
|---|---|---|
| **Phase 1** | 1.1–1.3 | 升级 Base UI `Popover.tsx`（支持外部卡片锚点、`collisionPadding`、`collisionAvoidance`）并新增 `Tooltip.tsx`；迁移全部输入区浮层至 Portal 锚定卡片外侧上方（实测与输入正文纵向重叠 **0 px**）；落地共享 `--chat-content-max-width` 轨道、无缝嵌合 Tucked Tray（水平内缩与底部嵌合各 8 px）与 `ChatDock` 40% 消息流保底高度 + 纯 CSS 弹性高度；重构极简工具栏（宽屏零多余 `...`、`ResizeObserver` 实测溢出才折叠、纯图标权限按钮 + Tooltip、按需模式芯片）与合并跨 Agent 统一模型/思考深度切换器（顶部全宽跨 Agent 搜索 + 左 Agent Rail + 中去杂音列表 + 右列/窄屏底格 Codex/Antigravity 思考深度面板 + 底部运行设置子视图）；新增安全本地分支接口 `GET /api/repo/git/branches` & `POST /api/repo/git/checkout`（精确 `refs/heads` 匹配、禁用 hooks 与分支猜测、复用 `_ACTIVE_RUN` 拒绝直写运行覆盖、拒绝 `--force`）与 22px 框下路径复制/原地分支切换器 |
| **Phase 2** | 2.1–2.3 | 引入最小 Tiptap/ProseMirror 依赖并隔离至 `vendor-editor`（仅由 `BotHome` 动态图引用，不进入 HTML 首屏 `index`）；实现 `PromptEditor.tsx` 纯文本 Schema 编辑器、严格中文 IME 组合态托管（拦截提交/菜单选择/异步清空）、按 `(workspace, project, session)` 持久化草稿与光标恢复（含 `DraftNotSaved` 降级提示）；实现行内原子 NodeView 胶囊（`@file`、`memory`、`#image`、`$skill`、`Pasted text` 点击预览且复制还原全文、异步上传原位插入、一次 `Backspace` 整块删除）与纯装饰实时 Markdown 代码块（语言标 + 可点击 `- [ ]` 任务框）；新增只读 `GET /api/canvases/{canvas_id}/skills` 与 `/api/projects/{project_id}/skills`（防根/子目录 symlink 越界、限 64 KiB 与 100 条上限、零 `yaml.load`）；升级 `/`（命令+技能）与模糊 `@`（记忆节点 + Bot `→` 二级下钻历史会话 + 字符高亮项目文件）Portal 菜单 |
| **Phase 3** | 3.1–3.3 | 实现划词浮出 Portal `[Quote] 加入对话`（`SelectionAddToChatPopover.tsx`）与输入框顶部 `ReplyStrip.tsx`（点击滚回并高亮原消息，发送/排队/插话时干净序列化，彻底告别向正文拼 `> xxx`）；扩展整对话窗格文件拖拽上传、`#1/#2` 编号缩略图角标、失败一键重试与灯箱内原生 Canvas 2D 画框编号标注器（`ImageAnnotator.tsx`，零新 npm 包、零硬编码 hex、导出 PNG 副本回插草稿）；新增后端 `POST /api/agent/sessions/{session_id}/queue/reorder`（锁内校验 `_sending` 与精确置换）、升级 `Interactions.approval_decision` 透传既有 `ApproveToolRequest.reason`（Claude 原生经 `deny.message` 回传并声明 `decline_feedback: true`，Codex/ACP 严守原生协议并落盘事件）及 `AnswerQuestionRequest.attachments` 安全解析；升级排队托盘支持拖拽/键盘重排、悬停显露、多行富编辑保留附件与 `⌘/Ctrl` 首条高亮，审批卡按协议能力诚实提示，提问卡支持附带截图回答 |
| **Phase 4** | 4.1–4.3 | 新增 `runtime/session_history.py` 与 `routers/session_history.py` 实现非破坏性 `POST /api/agent/sessions/{id}/fork` 与 `/rewind`（清空 `external_session` 映射、拒绝活跃运行/协调任务/活跃租约回滚、无原生 `resume_session_id` 时在 `packet.py` 注入有界 UTF-8 安全历史上下文、跨 `run_repo`/`bot_home`/`timelineRows` 一致过滤 `status='rewound'`）；在 `coding/output.py` / `output_snapshot()` / `bot_home.py` 持久化并透传有界 `reasoning_text`（≤32 KiB）、`reasoning_duration_ms`、完整长回复（放宽至 64 KiB）与工具轨迹；重建 Orca 级消息流（右对齐暖色用户气泡 + Rewind vs 全宽 AI 文档流 + Fork/回顶、乐观用户气泡与失败原地 `重试/编辑/去登录` 恢复、独立折叠 `ReasoningRow`、自然语言聚合 `ToolRunRow` 与结构化展开 + 魔数校验仓库图片预览、节拍 Markdown 可点击仓库文件链接与语义着色 `InlineTurnDiff`） |
| **Phase 5** | 5.1–5.3 | 完成全场景双主题实拍截图（含补拍 Claude 审批拒绝附言卡片、分屏双工作者与 320px 窄屏）逐屏目视验收；全量 6/6 架构与 UI 棘轮（`--prune` / `--require-dist`）、产品/无研究隔离/研究组 pytest、Vitest、38/38 Playwright E2E、`openspec validate --strict` 与隔离 macOS `.app`/`.dmg` 深度验签、镜像一致性及 6 次冷热侧车启动采样全部通过 |

### 1.2 源码与 6 道架构棘轮度量

| 指标 | v0.63 基线 | v0.64 验收 | 变化 |
|---|---:|---:|---:|
| 产品 Python 物理行（`packages/**/*.py`，排除测试） | 36,089（167 文件） | **36,820（176 文件）** | +731（安全分支/Skills/重排/协议/Fork&Rewind 模块化拆分） |
| 手写 TS / TSX 物理行（排除 `*.test.*` 与 `*.generated.*`） | 39,697（218 文件） | **41,721（243 文件）** | +2,024（Tiptap 编辑器、统一切换器、引用/标注/队列、气泡/思考/工具流） |
| `config/ratchets/max-lines.baseline` 超限豁免数 | 37 | **35** | **净降 2 个超限文件**（562 文件，0 报错） |
| `config/ratchets/frontend-boundaries.baseline` | 0 | **0** | 0 `CustomEvent` / 0 热 Map 整表订阅 |
| `config/ratchets/ui-design.baseline` 私有 CSS 硬编码 `#hex` | 0（0 文件） | **0（0 文件）** | 保持清零 |
| 允许私有 `.css` 文件数 | 6 | **6** | 零新增私有 CSS 文件 |
| `check_package_boundaries.py` 违规数 | 0（167 文件） | **0（176 文件）** | 零研究依赖泄漏 |
| OpenAPI 契约漂移 | 0 | **0** | 新增分支、Skills、重排、Fork/Rewind、审批/提问契约完全同步 |

### 1.3 前端分包与懒加载审计（gzip 字节）

| 分包 / 静态闭包 | v0.63 | v0.64 | 说明 |
|---|---:|---:|---|
| HTML 入口静态闭包（`index-40yJiU4y.js` 链） | 329,197 | **236,147** | **净降 93.0 KiB**（Tiptap `vendor-editor` 与 `MarkdownView` 均不进入首屏入口） |
| `BotHome` 静态闭包 | 431,065 | **586,187** | 含按需引入的 `vendor-editor`（120.0 KiB gzip）；4 个重型模块零静态引入 |
| `BotHome` 单包 | 100,803 | **68,030** | 进一步拆瘦 |
| `TaskPlanWorkbench`（懒加载） | 19,913 | **20,037** | 保持按需动态加载 |
| `RepoPage`（懒加载） | 12,130 | **12,117** | 保持按需动态加载 |
| `vendor-flow`（懒加载） | 43,055 | **43,054** | 保持按需动态加载 |
| `vendor-elk`（懒加载） | 438,436 | **438,436** | 保持按需动态加载 |

---

## 2. 全量自动化验证与双主题目视验收

### 2.1 最终执行命令与结果

```sh
openspec validate orca-chat-experience-v064 --strict
python3 scripts/ratchets/run_all.py --prune
python3 scripts/ratchets/run_all.py --require-dist
uv run --frozen --no-group research ruff check $(git diff --name-only -- '*.py') $(git ls-files --others --exclude-standard -- '*.py')
git diff --check
uv run --frozen --group research pytest -m research -ra
D=$(mktemp -d) && UV_PROJECT_ENVIRONMENT="$D/clean" uv run --frozen --no-group research pytest tests/test_r0_ratchets.py tests/test_v064_git_branches.py tests/test_v064_skills.py tests/test_v064_phase3.py tests/test_v064_phase4_history.py -ra && rm -rf "$D"
uv run --frozen --no-group research pytest -m "not research" -ra
(cd apps/desktop && npm test && npm run build && rm -rf test-results && MC_CAPTURES=/tmp/mcv064-p5-shots npx playwright test)
```

| 验证项 | 结果 | 备注 |
|---|---|---|
| `openspec validate orca-chat-experience-v064 --strict` | **valid** | — |
| 架构与 UI 棘轮（`--prune` 与 `--require-dist`） | **均 6/6 通过** | 562 文件、35 豁免、0 边界违规、0 硬编码 `#hex`、OpenAPI 零漂移、四大重包懒加载 |
| Ruff 与 `git diff --check` | **全部通过** | 全部变更/新增 Python 文件 0 报错 |
| 前端 Vitest（`npm test`） | **49 文件，290 passed** | 含新增 `PromptEditor.test.tsx`（8）、`phase3.test.tsx`（9）、`phase4` 相关单测 |
| 前端生产构建（`npm run build`） | **通过** | `tsc -b` + Vite 生产打包（3,031 模块） |
| 全量 Playwright E2E（`npx playwright test`） | **38/38 passed**（2.4m） | 覆盖 Phase 1–4 全部新场景及历史回归；`1440×900` / `1024×680` / `320×680` 双主题 0 px 横向溢出 |
| 产品后端与 MCP（`pytest -m "not research"`） | **450 passed**, 8 deselected（212.10s） | 含新增 `test_v064_git_branches.py`、`test_v064_skills.py`、`test_v064_phase3.py`、`test_v064_phase4_history.py` |
| 研究组（`pytest -m research`） | **102 passed**, 450 deselected（10.86s） | 零回归 |
| 干净无研究依赖临时 venv | **38 passed**（36 包，13.38s） | 零研究包依赖 |

### 2.2 全场景明暗双主题目视复核清单（`/tmp/mcv064-p5-shots/`）

所有关键场景均在合流构建后逐屏目视复核通过，全视口横向溢出均为 **0 px**、全部 Portal 浮层与编辑区纵向重叠均为 **0 px**：

1. **空态与极简工具栏**（`idle-1440-dark.png` / `idle-1440-light.png`）：宽屏无多余 `...`，左侧仅 `+` 与纯图标权限按钮，右侧收口为单一紧凑 `[图标] Model · 力度 ⌄` 与圆形主按钮，底部 22px 静默路径/分支/位置栏。
2. **统一跨 Agent 模型/思考深度切换器与分支/运行设置**（`switcher-1440-dark.png` / `switcher-1440-light.png` / `switcher-1024-dark.png` / `switcher-narrow-320-dark.png` / `branch-picker-1440-dark.png` / `runtime-settings-1440-dark.png`）：全部经 Portal 锚定输入卡片外侧上方，宽屏三列展示跨 Agent 搜索、Agent Rail、模型列表与 Codex/Antigravity 思考深度面板，320px 自动折叠为底部三列网格。
3. **Tiptap 行内原子胶囊、实时 Markdown 与 `/` / `@` 菜单**（`editor-pills-md-1440-dark.png` / `editor-pills-md-1440-light.png` / `editor-narrow-320-dark.png` / `slash-skills-1440-dark.png` / `slash-skills-1440-light.png` / `at-fuzzy-1440-dark.png` / `at-bot-drilldown-1440-dark.png`）：`@file` / `$skill` / `memory` / `Pasted text` 行内排布整洁，代码块语言标与 `- [x]` 勾选框清晰，`/` 命令+技能与 `@` 模糊高亮/Bot `→` 下钻会话零遮挡。
4. **引用条、无缝嵌合排队托盘、编号图片标注器与审批/提问卡**（`reply-queue-1440-dark.png` / `reply-queue-1440-light.png` / `queue-multiline-edit-1440-dark.png` / `image-annotator-1440-dark.png` / `approval-decline-note-1440-dark.png` / `approval-question-dock-1440-dark.png` / `phase3-narrow-320-dark.png`）：排队托盘 8px 无缝嵌合、多行编辑与 `Ctrl` 首条高亮同步、灯箱编号框清晰、Claude 审批拒绝附言框与提问附图均停靠清晰。
5. **Orca 级消息流、分叉/回滚、乐观恢复与双栏分屏**（`transcript-rich-1440-dark.png` / `transcript-rich-1440-light.png` / `optimistic-error-1440-dark.png` / `forked-session-1440-dark.png` / `phase4-narrow-320-dark.png` / `split1440.png` / `home1024.png`）：右对齐暖色用户气泡、独立折叠 `ReasoningRow`、自然语言 `ToolRunRow` 与结构化展开、可点击仓库文件路径、语义着色 Diff、原地 `重试/编辑/去登录` 恢复及分叉独立会话均层次清晰、零溢出。

---

## 3. 隔离 macOS 打包、验签与启动基准

构建与产物完全隔离于 `/Users/linkwind/Code/MemCanvas/apps/desktop/src-tauri/target/orca-chat-v064/release/bundle`（搭配临时目录新构建并通过 HTTP/MCP 冒烟测试的 `--onedir` sidecar，构建后已清理临时暂存目录），`git status -s apps/desktop/src-tauri` 为空，未触碰系统已安装应用或历史打包目录。

| 产物 | 体积 | SHA-256 |
|---|---:|---|
| `macos/MemCanvas.app`（内容树摘要） | 50.67 MiB | `88c7c53a6b9d18b4f17fd893aff53e4a580dff7d31d25de11b13a57dd514b2b6` |
| `dmg/MemCanvas_0.3.0_aarch64.dmg` | 27.61 MiB | `812c05bc1fe0689f310c5185338073f67f80528fc7565574d0f8f4f12b1ae8d9` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-desktop` | — | `bf143fe9d15f5719ba7a8e7f1c0210c8df12520dcc7ad90c9d1f91a4354c70a5` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-sidecar` | — | `40f0448240701048ef8e0fbb7fe4213534e299a884bd766b7a3575f24e2b2bfb` |

- **签名与镜像校验**：原 `.app` 与只读挂载 DMG 后 `ditto` 拷贝的 `.app` 均通过 `codesign --verify --deep --strict --verbose=2`（`valid on disk` / `satisfies its Designated Requirement`，本地 ad hoc 签名，未公证）；`hdiutil verify` 通过；原包与镜像副本的内容树 SHA-256 及双二进制逐字节完全一致。
- **内置引擎冷/热启动采样**（DMG 副本 `memcanvas-sidecar --sidecar --port 0 --host 127.0.0.1`，独立临时 `HOME` / `CFFIXED_USER_HOME` / `MEMCANVAS_MODEL_CACHE_PATH` 与随机 Bearer Token，6 次全新进程）：

| 耗时（ms，自进程启动计时） | 首次冷启动 | 热 1 | 热 2 | 热 3 | 热 4 | 热 5 | 热启动中位数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `stdout ready` | **1,175.7** | 513.6 | 477.8 | 476.8 | 473.6 | 505.3 | **477.8** |
| 完成 `/api/health` + `/api/workspace` + `/api/coding-agents/catalog` | **1,291.4** | 595.3 | 560.9 | 557.7 | 562.9 | 598.8 | **562.9** |

6/6 健康检查、授权工作区及模型目录接口全部返回 HTTP 200，关闭 stdin 后 6/6 以退出码 `0` 干净退出。

---

## 4. 体验精修补充验收（模型记忆 · 拖动强度胶囊 · 全自动项目记忆 · 清单优先视图）

基于用户实测反馈，在不改动外层壳子且保留全部 5 项高价值对话能力的前提下，由 **Codex (`gpt-6.3-astra / high`)** 分 Phase A / Phase B 串行实施、主线程独立审查、修补并完成全量回归与重打包：

### 4.1 核心改造点
- **Phase A（Codex `gpt-6.3-astra / high`，thread `01a29e10-d9c1-7412-af48-1c68445162fc` + 主线程零溢出修补）**：
  - 后端 `CodingPreferences` 新增按 Agent 持久化的 `last_used_agent` / `last_used_models` / `last_used_efforts`，新建会话、Bot 主会话与重启客户端自动加载上次具体模型与推理强度，空模型永不覆盖已记住配置；
  - 彻底移除对话模型切换器与触发器上的 `CLI 默认` / `跟随 CLI` 概念；
  - 将 6 行垂直文字 `EffortPanel` 替换为 Orca 风格底部 `38px` 可拖动胶囊滑块 `EffortSlider.tsx`（紧凑双列 `440px` 弹窗、22px 圆形滑块跟手拖动/点击/方向键调节、不支持强度的模型保留等高禁用态、调强度保持弹窗不关）。
- **Phase B（Codex `gpt-6.3-astra / high`，thread `01a29e23-83c3-7e51-9325-39012fd7d30e` + 主线程画布重载恢复与漂移断言修补）**：
  - 新增 `forgotten_memories` SQLite 防回写墓碑表（事务内幂等建表）与零 LLM 回合结束自动记忆引擎 `coding/auto_memory.py`（每轮最多沉淀 3 条决策/约束/约定/架构，过滤闲聊、NFKC 规范化防密钥与提示词注入、自动去重与原地更新、附带变更文件 `sha256` 代码引用指纹、Re-Add Guard 阻止已忘记条目回写，除非用户在当轮明确重提）；
  - 更新 `orchestration/ambient.py` 自动注入 `auto_captured` 记忆，实现跨 Codex/Claude/Gemini/Antigravity 共享；
  - 移除对话流里的手动 `AdoptAnswer`（「采纳为项目记忆」按钮），新增静默折叠回执 `MemoryUpdatedRow.tsx`（`🧠 已自动记住 N 条项目记忆 ⌄`，展开支持一键「忘记」与撤销吐司、直达项目记忆清单）；
  - 新增清单优先视图 `ProjectMemoryListView.tsx` 与 `/api/canvases/{id}/memory/items` / `forget` / `forgotten` / `restore` REST 路由：侧栏「项目记忆」默认打开清爽事实清单（顶部 Quick-Add、搜索/分类/代码漂移筛选、行内编辑、一键图谱定位、一键忘记、底部可展开「已忘记」恢复抽屉），顶部提供 `清单 | 空间图谱` 分段切换。

### 4.2 最终全量回归与重打包结果
| 检查项 | 结果 |
|---|---|
| `openspec validate orca-chat-experience-v064 --strict` | **valid** |
| 6/6 架构与 UI 棘轮（`--prune --require-dist`） | **6/6 通过**（578 文件 / 超限豁免进一步降至 **31** / 0 边界违规 / 0 硬编码 `#hex` / OpenAPI 零漂移） |
| Ruff（变更/新增 Python 文件）与 `git diff --check` | **全部通过** |
| 产品后端 pytest（`pytest -m "not research"`） | **462 passed**（含 `test_v064_model_memory.py`、`test_v064_auto_memory.py`） |
| 研究组 pytest（`pytest -m research`） | **102 passed** |
| 干净无研究依赖临时 venv（36 包） | **50 passed** |
| 前端 Vitest（`npm test`） | **52 文件，302 passed** |
| Playwright E2E（全量 39 项覆盖） | **全部通过**（含 `composer-t3`、`orca-chat`、`m2-memory`、`smoke`、`phase4-v064` 双主题与 320px 零溢出实拍） |
| 隔离 `.app`（`50.94 MiB`，树 SHA-256） | `7a5647852557b6db80a62d72f4d50eef599e201aaee9b24c9b41156960109640`（`codesign --verify --deep --strict` 通过，与 DMG 副本全等） |
| 隔离 `.dmg`（`27.64 MiB`，SHA-256） | `705f6da61a773b17d42d03ace1a1ebab2c632c8311130866138bd0bd5e67d395`（`hdiutil verify` 通过） |
| 侧车冷/热启动（6 次独立进程，含 `coding-preferences` 校验） | 冷启动 `1,023.8 ms`，5 次热启动中位数 **`476.2 ms`**（API 握手热中位数 `564.8 ms`，6/6 HTTP 200 与退出码 `0`） |

---

## 5. Wave C 补充验收（Antigravity 全链路适配 · 模型选择体验与去重重构）

针对实测指出的两项痛点（「Antigravity 没适配」「模型选择不太合理」），核心工程由 **Codex (`gpt-6.3-astra / high`，thread `01a29e5e-b683-7800-bb6b-164622034334`)** 实施并完成 OpenAPI 契约同步，主线程完成实机 `agy 1.6.2` 端到端探活、三处关键收口修补（`agy` 冷探测 `15s` 超时、`probe_account` 邮箱/方案解析、`Orchestrator` 无虚假强度选项与 `resolveModel` 勾选/别名归一化）、全量测试矩阵、双主题截图目视复核与隔离 macOS 重打包：

### 5.1 核心改动与实机探活要点
- **Antigravity（`agy`）全链路适配**：
  - 后端：`antigravity.py` 切为 ACP 优先（`transports=("acp", "stream-json")`、`effort_transports=("acp", "stream-json")`、`approvals=True`、`account_probe=True`、`folder_read_only=True`、`acp_supports_model_override=True`），新增 `antigravity_models.py` 与 `acp_options.py`（通过 `session/set_config_option` / `session/set_model` 解析并写入模型与 `thought_level`），`probes/antigravity.py` 支持实时 stderr OAuth 快速失败与 `~/.gemini/antigravity-cli/settings.json` 读取，`service.py` 对 `agy` 启用 `2.5×`（`15.0s`）冷探活超时，`probe_account` 解析 `Signed in as <email> (<plan>)`。
  - 前端：`useInspectorStore.ts` 默认 ACP 优先、`ThreadComposer.tsx` 放开普通非 Git 文件夹支持、`AgentAccounts.tsx` / `SettingsPanes.tsx` / `CatalogStatus.tsx` 补齐 Antigravity 账户卡片（`Orbit` 图标、`agy login` 指引）与 OpenAPI `AccountAgent` 联合类型。
  - **本机实机验证（`agy 1.6.2`）**：`/api/coding-agents/agy/account` 返回 `{"status": "signed_in", "email": "djaron09@gmail.com", "plan": "Google OAuth"}`；`/api/coding-agents/catalog` 返回全部 8 个真实模型及精确强度档位（`Gemini Neon / Helium / Hydrogen` `low..xhigh`，`Gemini Carbon / Claude Opus 5.5 / Sonnet 5.5` `low..high`，`Orchestrator (Neon/Carbon)` 诚实无强度选项 `[]`）；真实 1 轮 `agy acp --stdio`（`gemini-4-carbon` / `low` / `read-only`）端到端返回正常 delta。
- **模型选择交互与去重修复**：
  - `catalog/models.py` 对 Claude 同义别名（`opus`/`sonnet`/`haiku` 均指向 `claude-opus-5-5`）去重为单一 `Opus 5.5`，并为裸 `Fable` 自动补齐版本号 `Fable 5.1`（实机 `claude` 干净返回 `Opus 5.5` + `Fable 5.1`）；
  - `ModelEffortSwitcher.tsx` + `modelCatalog.ts`：规范 Agent Rail 顺序（`codex, claude, agy, gemini, dsh, custom`）并增加未登录/错误状态圆点，列表顶部固定展示当前浏览 Agent 标题与 `当前` / `未登录` 徽章；点击模型即选中并关闭弹窗；浏览其他 Agent 时底部 `EffortSlider` 保持可拖动并直接切换；未登录时隐藏无效的「使用 `<Agent>`」按钮；统一 `resolveModel` 与激活勾选态（含 `resolved_model` 与 `agy` 带级联后缀模型 ID）。

### 5.2 Wave C 最终回归与重打包结果
| 检查项 | 结果 |
|---|---|
| `openspec validate orca-chat-experience-v064 --strict` | **valid** |
| 6/6 架构与 UI 棘轮（`--prune --require-dist`） | **6/6 通过**（585 文件 / 超限豁免进一步降至 **29** / 0 边界违规 / 0 硬编码 `#hex` / OpenAPI 零漂移；HTML 入口 gzip `237.3 KiB`） |
| Ruff（变更/新增 Python 文件）与 `git diff --check` | **全部通过** |
| 产品后端 pytest（`pytest -m "not research"`） | **474 passed** |
| 研究组 pytest（`pytest -m research`） | **102 passed** |
| 干净无研究依赖临时 venv（34 包） | **85 passed**（含 `test_v063_catalog_probes`、`test_v063_catalog_sync_cache`、`test_v064_model_memory`、`test_v064_auto_memory`、`test_phase4_acp`） |
| 前端 Vitest（`npm test`） | **52 文件，306 passed** |
| 全量 Playwright E2E（`npx playwright test`） | **39/39 passed**（3.6m，含新增 Antigravity 离线目录与模型/强度回归；双主题/320px/账户页截图目视复核于 `/tmp/mcv064-agy-shots/`） |
| 隔离 `.app`（`50.72 MiB`，树 SHA-256） | `3f84e340126d49d56052859e57657d5c6ab0f2d8d47be75e71c6f8d313722f6f`（`codesign --verify --deep --strict` 通过，与 DMG 副本全等） |
| 隔离 `.dmg`（`27.65 MiB`，SHA-256） | `10b626ce5be2e7d4babae613e321d385eccd5e4f1aa9f585f63233dcc29fd9cd`（`hdiutil verify` 通过） |
| 双二进制 SHA-256（`memcanvas-desktop` / `memcanvas-sidecar`） | `eada99b1605e312297d85e1afe2ce8eb9d565e1c0b80625df388cae85931bcb6` / `d2037517d38de46fd3785965453386de65d0b09176e34811a8603c4f4d06fa7c` |
| 侧车冷/热启动（6 次独立进程，含 `coding-preferences` 与 `agy/account` 校验） | 冷启动 `1,301.5 ms`，5 次热启动中位数 **`520.0 ms`**（5 接口握手热中位数 `763.6 ms`，6/6 HTTP 200 与退出码 `0`） |

---

## 6. 真实模型上下文窗口上报补充验收（对齐 Orca，消除硬编码预算兜底）

针对实测指出的「上下文用量不对应模型真实窗口、疑似硬编码」问题，对照 Orca 源码（`codex-context-usage.ts`、`acp-context-usage.ts`、`claude-context-usage.ts`、`structured-agent-session-context-usage.ts`、`NativeChatContextUsageRing.tsx`）完成了端到端修复与验证：

### 6.1 根因与核心改动
- **根因定位**：`codex_app_server.py` 从未解析 `thread/tokenUsage/updated`，`acp.py` 从未解析 ACP `session/update` 的 `usage_update`，导致 Codex 与 Antigravity 始终缺少真实 `context_window`；而 `ContextUsagePopover.tsx` 在 `windowKnown` 为假时直接兜底读取 MemCanvas 的硬编码记忆包编译预算 `compiled_context_tokens / context_budget`（`1200/1600/2000`），将其错误呈现为模型上下文窗口。
- **后端协议接入（零硬编码模型窗口表）**：
  - 新增 `coding/context_usage.py` 与 `AgentEventType` 事件 `coding.context_usage`（同步至 `openapi.json` 与 `schema.generated.ts`），经 `NormalizedStreamEvent(kind="context_usage")` 与 `output.py` 统一实时推送并持久化到 `packet_budget.context_tokens` / `context_window`；
  - **Codex App Server**（`codex_app_server.py`）：解析 `thread/tokenUsage/updated` 中的 `tokenUsage.last.totalTokens` 与 `tokenUsage.modelContextWindow`（缺省时不猜窗口）；
  - **ACP / Antigravity**（`acp.py`、`antigravity.py`）：解析 `sessionUpdate == "usage_update"` 的 `used` 与 `size`（跳过 `used == 0` 初始种子），同时提取 `_meta.antigravity.turnUsage` / `session/prompt` 的 billing token；
  - **Claude Code**（`claude_session.py`）：忽略子代理（`parent_tool_use_id`）占用、在 `compact_boundary` / `conversation_reset` 清空旧占用、按 Orca 公式仅统计 `input + cache_creation + cache_read`、支持 `init` `[1m]` 提示与 `result.modelUsage` 的精确 `initModel` / `canonicalModel` 匹配（含 `opusplan` 隔离）。
  - **本机实机验证（`agy 1.6.2`）**：执行真实 `gemini-4-carbon` ACP 回合，实时收到 `coding.context_usage` 与持久化 `16480 / 1048576`（`16.5k / 1M`）。
- **前端对齐 Orca**（`ContextUsagePopover.tsx`、`ComposerToolbar.tsx`、`composer.css`）：
  - 彻底移除对 `compiled_context_tokens / context_budget` 的兜底，无真实 `context_window` 时隐藏进度环；
  - 对齐 Orca `formatContextTokenCount`（`16.2k / 1M (1.5%)`）与 `90%` 红色告警阈值；
  - 切换 Agent 或模型后自动隐藏旧模型过时上下文读数；将 MemCanvas 本轮注入的记忆包拆分在底部分隔区块清晰标示。

### 6.2 最终回归与重打包结果
| 检查项 | 结果 |
|---|---|
| `openspec validate orca-chat-experience-v064 --strict` | **valid** |
| 6/6 架构与 UI 棘轮（`--prune --require-dist`） | **6/6 通过**（587 文件 / 超限豁免 **29** / 0 边界违规 / 0 硬编码 `#hex` / OpenAPI 零漂移；HTML 入口 gzip `237.3 KiB`） |
| Ruff 与 `git diff --check` | **全部通过** |
| 产品非研究 pytest / 研究组 pytest / 34 包隔离环境 | **478 passed** / **102 passed** / **69 passed**（含新增 `test_v064_context_usage.py`） |
| 前端 Vitest / Playwright E2E | **52 文件 306 passed** / **39/39 passed** |
| 隔离 `.app`（`50.73 MiB`，树 SHA-256） | `060dd1e73b8faa667f21caf61b4e951516735c86e870bb482fd43be7068bcb7c`（`codesign --verify --deep --strict` 通过，与 DMG 副本全等） |
| 隔离 `.dmg`（`27.65 MiB`，SHA-256） | `5d68fbf1a4d6a8adf599a363ba3fd988272919c2350fde08ba4cc977fdb5eabb`（`hdiutil verify` 通过） |
| 双二进制 SHA-256（`memcanvas-desktop` / `memcanvas-sidecar`） | `0e55d9631d47a1ce0c0b078e79d95b762654c739da4a891a6a9a05cbf510a48b` / `d287bf5c7e1d31d905bbccac97ea80ed036902dab57bf4dfa457cb23108f23ee` |
| 侧车冷/热启动（6 次独立进程） | 冷启动 `1,232.9 ms`，5 次热启动中位数 **`702.8 ms`**（6/6 HTTP 200 与退出码 `0`） |
