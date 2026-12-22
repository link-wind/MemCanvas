# MemCanvas v0.62 验收记录

2026-12-22 · macOS arm64 · `t3-composer-parity-v062` · C1–C3 与验收（1.1–4.2 全部完成）

验收对象为当前工作树（基于 v0.61 提交 `caa0162`，对齐 T3 Code 聊天输入框体验：5 项冗余减法、拆分模型/推理力度胶囊与跨 CLI 统一搜索、24px Git 分支与工作区模式环境条、T3 键盘工作流、统一胶囊栏去裸语法、>16 KiB 大粘贴自动折叠与跨 Codex/Claude/Gemini 多模态附件全链路）。版本号沿用仓库 `0.3.0`，`v0.62` 为本次迭代代号。未修改 SQLite 表结构、`src-tauri/` 源码、`/Applications/MemCanvas.app`、历史打包目录或个人工作区；未提交或推送 Git。

---

## 1. 交付范围与架构度量

### 1.1 四阶段交付摘要

| 阶段 | 任务 | 核心交付 |
|---|---|---|
| **C1** | 1.1–1.3 | 新增 `coding/attachments.py` 与 `routers/attachments.py`，提供工作区隔离 `.memcanvas/attachments/` 落盘与 `POST/GET/DELETE /api/canvases/{canvas_id}/composer-attachments`（图片 ≤ 10 MiB、文件 ≤ 25 MiB、正则 ID 与路径越界校验）；打通 `schemas.py`、`turn_queue.py`、`packet.py`、`launch.py`、`execution.py`、`runner.py`、`codex_app_server.py`（`localImage` + `exec -i`）、`claude_session.py`（Anthropic base64 `image` 块）与 `acp.py`（ACP `image` 块）；同步 `openapi.json`、`schema.generated.ts`、`sessionApi.ts` 与 `tests/test_composer_attachments.py`（4 项全绿） |
| **C2** | 2.1–2.3 | 落地 5 项减法（移除普通打字跳出的 `ChatReferences` 条并由 `/plan` 承接草稿；无用量时隐藏 `ContextUsagePopover` 空圆环；删除运行中 `.mc-status` 额外条；统一顶部托盘视觉；重构 `AgentModelPopover.tsx` 去掉主区重复执行器下拉并升级为跨 CLI 一级分组统一搜索）；新增共享目录缓存 `useCatalogCache.ts`、独立推理力度胶囊 `EffortPopover.tsx`、24px Git 分支/工作区环境条 `ComposerEnvBar.tsx` 与 `usePromptHistory.ts`（`↑/↓` 历史回溯保留未发草稿、`Shift+Tab` 权限循环、`⌘/Ctrl+Shift+M/E/A` 浮层快捷键、`/clear` / `/diff` / `/new` / `/effort` 斜杠命令及斜杠 Steer 守卫） |
| **C3** | 3.1–3.3 | 新增 `useComposerMediaStore.ts`（按 `sessionId` Keyed 隔离附件/记忆引用/历史）、`useComposerUploads.ts`（`Cmd+V` 贴截图、拖拽上传 + Drop 遮罩、>16 KiB 大粘贴自动折叠及 `⌘/Ctrl+Shift+V` 原样直贴）与 `ComposerPillBar.tsx`（图片缩略图 + Lightbox 预览、文本附件行数/体积预览、记忆节点干净胶囊去 `@HEAD:id` 裸语法 + 发送时无损序列化、Diff 行批注统一收纳）；`+` 菜单内置本地文件上传入口；全量 E2E 压测中顺带定位并修复了 `routers/sessions.py:create_session` 的 `_switch_lock` ↔ `SQLiteStore._lock` ABBA 锁序死锁（修复后 `p4-full-loop` 连续 10/10 通过） |
| **验收** | 4.1–4.2 | 实拍 6 张 1440×900 明暗双主题截图逐屏审查（现场微调 `.mc-models` 高度消除末项半截裁剪并为 `.mc-pill-bar` 增加发丝分隔线后复拍确认）；6/6 架构与 UI 棘轮、Vitest、28/28 全量 Playwright E2E、全量产品/干净/研究组 pytest 与隔离 macOS `.app`/`.dmg` 验签及冷热启动采样全绿 |

### 1.2 源码与 6 道架构棘轮度量

| 指标 | v0.61 基线 | v0.62 验收 | 变化 |
|---|---:|---:|---:|
| 产品 Python 物理行（`packages/**/*.py`，排除测试） | 34,641（156 文件） | **35,042（158 文件）** | +401（新增 `attachments.py` 与 `routers/attachments.py`） |
| 手写 TS / TSX 物理行（排除 `*.test.*` 与 `*.generated.*`） | 38,085（209 文件） | **39,577（216 文件）** | +1,492（新增 7 个 composer 模块） |
| `config/ratchets/max-lines.baseline` 超限豁免数 | 37 | **37** | 0 新增超限（499 文件，0 报错） |
| `config/ratchets/frontend-boundaries.baseline` | 0 | **0** | 0 `CustomEvent` / 0 热 Map 整表订阅 |
| `config/ratchets/ui-design.baseline` 私有 CSS 硬编码 `#hex` | 0（0 文件） | **0（0 文件）** | 保持清零 |
| 允许私有 `.css` 文件数 | 6 | **6** | 零新增私有 CSS 文件 |
| `check_package_boundaries.py` 违规数 | 0（156 文件） | **0（158 文件）** | 零研究依赖泄漏 |
| OpenAPI 契约漂移 | 0 | **0** | 新增 3 个附件端点与 Schema 严格同步 |

### 1.3 前端分包与懒加载审计（gzip 字节）

| 分包 / 静态闭包 | v0.61 | v0.62 | 说明 |
|---|---:|---:|---|
| HTML 入口静态闭包（`index-CuBsSgZD.js` 链） | 319,658 | **326,180** | +6.37 KiB（零新增 npm 依赖，未引入 Lexical） |
| `BotHome` 静态闭包 | 423,499 | **427,995** | +4.39 KiB；4 个重型模块均未静态引入 |
| `BotHome` 单包 | 100,687 | **100,750** | +63 B |
| `TaskPlanWorkbench`（懒加载） | 19,943 | **19,915** | 保持按需动态加载 |
| `RepoPage`（懒加载） | 12,147 | **12,128** | 保持按需动态加载 |
| `vendor-flow`（懒加载） | 43,055 | **43,055** | 保持按需动态加载 |
| `vendor-elk`（懒加载） | 438,436 | **438,436** | 保持按需动态加载 |

---

## 2. 自动化验证与双主题视觉审查

### 2.1 最终执行命令与结果

```sh
openspec validate t3-composer-parity-v062 --strict
python3 scripts/ratchets/run_all.py --prune
python3 scripts/ratchets/run_all.py --require-dist
(cd apps/desktop && npm run build && npm test && npx playwright test --reporter=list)
uv run --frozen --no-group research pytest -m "not research" -ra
uv run --frozen --group research pytest -m research -ra
D=$(mktemp -d) && UV_PROJECT_ENVIRONMENT="$D/clean" uv run --frozen --no-group research pytest tests/test_composer_attachments.py tests/test_r0_ratchets.py -ra && rm -rf "$D"
git diff --check
```

| 验证项 | 结果 | 备注 |
|---|---|---|
| `openspec validate t3-composer-parity-v062 --strict` | **valid** | — |
| 架构与 UI 棘轮（`--prune` 与 `--require-dist`） | **均 6/6 通过** | 499 文件、37 豁免、0 边界违规、0 硬编码 `#hex`、OpenAPI 零漂移、四大重包懒加载 |
| 前端生产构建（`npm run build`） | **通过** | `tsc -b` + Vite 2,955 模块（6.68s） |
| 前端 Vitest（`npm test`） | **45 文件，239 passed** | 含扩充后的 `composer.test.tsx`（8）与 `ThreadComposer.test.tsx`（7） |
| 全量 Playwright E2E（`npx playwright test`） | **28/28 passed**（2.1m） | 含新增 `composer-t3.spec.ts`；1440×900 / 1024×680 / 320×680 明暗双主题 0 px 溢出；`p4-full-loop` 修复死锁后连续压测 10/10 通过 |
| 产品后端与 MCP（`pytest -m "not research"`） | **378 passed**, 8 deselected（164.53s） | 含新增 `tests/test_composer_attachments.py`（4） |
| 研究组（`pytest -m research`） | **102 passed**, 378 deselected（10.79s） | 零回归 |
| 干净无研究依赖临时 venv | **12 passed**（36 包，6.05s） | 零研究包依赖 |
| `git diff --check` | **通过** | 无空白或冲突标记 |

### 2.2 双主题实景截图逐屏审查结论（6 张实拍）

通过真实本机 Chrome（`channel: "chrome"`）在 1440×900 实拍暗色与浅色主题并逐屏检查：
1. **空态清爽输入框（明/暗）**：打字时不弹出「用这段话起草分工」条、无空上下文圆环；底部左列 `[+]` + `[👁 只读]`、右列 `[Codex CLI · GPT-5.4 ▾]` + `[⏱ medium ▾]` + 圆形主发送按钮；框下 24px 极轻环境条展示 `feat/composer-v062 +1` 与 `本机工作区` 一键切换。
2. **跨 CLI 统一分组搜索浮层（暗）**：顶部搜索框与单图标刷新按钮同行，下方按 `Codex CLI` / `Claude Code` 分组直出模型，高级选项收纳于折叠面板；首拍发现 `Claude Haiku` 底部被 `max-height: 24vh` 半截裁剪，放宽至 `min(32vh, 280px)` 后复拍确认完整无裁剪。
3. **统一胶囊栏（明/暗）**：PNG 截图缩略图卡片（`composer-ui.png · 6.0 KB`）、>16 KiB 自动折叠文本卡片（`pasted-451lines.txt · 451 行 · 23.7 KB`）与干净记忆节点胶囊（`决策 · 附件传输约束`）与下方正文字段以发丝线自然分隔，输入框正文无任何 `@HEAD:` 裸语法泄露。
4. **运行中排队态（暗）**：顶部排队卡与输入框衔接自然，无 `.mc-status` 额外行，运行占位符直接提示 `Enter 加入队列 · ⌘/Ctrl↵ 实时插话`，主按钮切换为停止方块。

---

## 3. 隔离 macOS 打包、验签与启动基准

构建与产物完全隔离于 `/Users/linkwind/Code/MemCanvas/apps/desktop/src-tauri/target/t3-composer-v062/release/bundle`（搭配临时目录新构建的 `--onedir` sidecar），未修改 `src-tauri/` 源码、历史打包目录或系统已安装应用。

| 产物 | 体积 | SHA-256 |
|---|---:|---|
| `macos/MemCanvas.app`（内容树摘要） | 50.48 MiB | `405c6e9376ba3fb43f603aa153dfc758cab0f69bbdc68d107cb7f207f0d659d8` |
| `dmg/MemCanvas_0.3.0_aarch64.dmg` | 27.37 MiB | `e3f77809829dc9195b252f6feefc1f7a73c759c0915ec71d9a984400b48c17c5` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-desktop` | — | `e9daf208763e4cf2efed145f06f1b9b04e21485a387b8d64918a289ef0e8533a` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-sidecar` | — | `a70848fa88058f7ffc03bdea73eaaef9e87ea16e38191d59438a6c6babb356fa` |

- **签名与镜像校验**：原 `.app` 与只读挂载 DMG 后 `ditto` 拷贝的 `.app` 均通过 `codesign --verify --deep --strict --verbose=2`（`valid on disk` / `satisfies its Designated Requirement`，本地 ad hoc 签名，未公证）；`hdiutil verify` 返回通过；原包与镜像副本的内容树 SHA-256 与双二进制逐字节全等。
- **内置引擎冷/热启动采样**（DMG 副本 `memcanvas-sidecar --sidecar --port 0 --host 127.0.0.1`，独立临时 `HOME` / `CFFIXED_USER_HOME` 与随机 Bearer Token，6 次全新进程）：

| 耗时（ms，自进程启动计时） | 首次冷启动 | 热 1 | 热 2 | 热 3 | 热 4 | 热 5 | 热启动中位数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `stdout ready` | **941.7** | 445.2 | 476.8 | 431.6 | 427.2 | 433.0 | **433.0** |
| 完成 `/api/health` + 授权 `/api/workspace` | **1031.6** | 523.1 | 557.1 | 506.6 | 501.5 | 508.4 | **508.4** |

6/6 健康检查与授权工作区请求返回 HTTP 200（路径隔离于临时 `HOME`），关闭 stdin 后 6/6 以退出码 `0` 干净退出。
