# MemCanvas v0.63 验收记录

2026-12-22 · macOS arm64 · `redesign-model-catalog-v063` · Phase 1–5（1.1–5.3 全部完成）

验收对象为当前工作树（基于已归档推送的 v0.62 提交 `426fef2`），按 Orca 模型目录架构与 Codex / Antigravity 思考力度交互范式重构 MemCanvas 模型管理服务与前端选择器。所有工程实施由 **Codex (`gpt-6.3-astra / high`)** 分阶段执行、主线程逐阶段独立审查与实机复验。版本号沿用仓库 `0.3.0`，`v0.63` 为本次迭代代号。未修改 `src-tauri/` 源码、`/Applications/MemCanvas.app`、历史打包目录（`t3-composer-v062`）或真实用户缓存/工作区；未提交或推送 Git。

---

## 1. 交付范围与架构度量

### 1.1 五阶段交付摘要

| 阶段 | 任务 | 核心交付 |
|---|---|---|
| **Phase 1** | 1.1–1.3 | 将 `coding/catalog.py` 转换为包 `coding/catalog/`；移除硬编码 `_FALLBACK` 假列表；建立 `status / source / stale / catalog_epoch / revision / configured_model / configured_effort / EffortOption` 契约与 `efforts` 单向派生、弱→强排序、Claude 别名消歧与 Codex 旧模型分类；升级 `DriverCapabilities.effort_transports` 补齐 Codex `exec`（含 `resume`/非 Git/`-i`）`-c model_reasoning_effort=` 与 Claude fallback `--effort`；区分 `launch.py` / 会话更新的缺省 vs 显式重置；修复 `EffortPopover` 改力度隐式固化默认模型（R2）与 `BotDefaultsFields` 自定义输入焦点/错误力度继承，并补修 Claude `configured_model` 经 `resolved_model` 匹配边界 |
| **Phase 2** | 2.1–2.3 | 新增 `catalog/identity.py` 与 `catalog/probes/{process,codex,claude,antigravity}.py`：最小白名单探针环境、项目外空 `cwd`、输出/帧上限、单读循环与进程组回收；实现 Codex（`-c project_root_markers=[] approval_policy=on-request features.plugins=false` + `account/read` + `config/read` + 分页 `model/list` + `models_cache.json` 新鲜度判定）、Claude（`--strict-mcp-config --no-session-persistence --setting-sources user` 三条 `control_request`）、Antigravity（`agy models` 原样保留变体 ID）零对话探针；明确禁止 Gemini 会话枚举（`session_required`，仅运行时观测）与工作区 `cli_override` / `dsh` / `custom` 自动执行 |
| **Phase 3** | 3.1–3.3 | 新增 `catalog/persistence.py`：用户级私有 SQLite 缓存（`~/.memcanvas/model-catalog-v2.sqlite3`，`0700`/`0600`、WAL 行事务、防 symlink/损坏隔离、敏感信息红线校验）与完整 SHA-256 `inputStamp`（含 macOS Keychain 不可验证账户连续性降级保护）；在 `catalog/service.py`、`routers/system.py`、`runtime/{lifespan,event_bus,execution}.py` 落地账户基础目录 + 项目内存观测双层隔离、`generation/epoch/revision` 守卫、`GET /catalog?wait_ms=` 总预算等待、受控限流预热（`Semaphore(2)`）与显式 `scope="workspace"` WS `catalog.updated` 广播；前端统一至 `stores/useCatalogStore.ts`（绑定 `client + workspace + project + generation`，`runtimeSync` 不抬升 `globalRev`，WS 首次建连与 `sync.reset` 自动补水合，Composer / `BotDefaultsFields` / `AgentAccounts` 三视图实时同步） |
| **Phase 4** | 4.1–4.3 | 重构 `AgentModelPopover.tsx` 为 Orca 风格左侧 38px Agent 图标栏（浏览不保存，搜索高亮匹配 Agent）+ 右侧无杂音纯模型列表（紧凑 `[图标] Model` 触发器与完整无障碍 `aria-label`、去 `精选`/`默认` 徽章、`跟随 CLI 默认`、旧模型折叠 `更多模型 (N) ›` 且选中可见、诚实骨架屏/未登录/重试状态、当前 Agent 始终一步输入自定义 ID、底部 `管理本机 Agent…`）；移除 `<details> 高级选项` 并在工具栏更多菜单落地「会话运行设置…」（协议/位置/恢复自动）；重构 `EffortPopover.tsx` 为 Codex/Antigravity 风格 4 格动态 `<EffortBars />` + 友好双语名称/1 行描述垂直 `menuitemradio` 菜单（`min(100%, 300px)`、键盘导航、`跟随 CLI`、切换模型不擅自升档、`Cmd/Ctrl+Shift+E` 无力度守卫） |
| **Phase 5** | 5.1–5.3 | 升级离线 CLI 夹具（`codex_cli.py` 支持组合 RPC 状态机、隔离 `CODEX_HOME` 与 `MEMCANVAS_MODEL_CACHE_PATH`）与全部 Vitest/Playwright 套件；实拍 6 张 `1440×900` / `1024×680` / `320×680` 明暗双主题截图目视验收通过；通过全量 6/6 棘轮、产品/研究/干净临时 venv pytest、Vitest、29/29 Playwright E2E、OpenSpec 严格校验及隔离 macOS `.app`/`.dmg` 验签与冷热启动基准 |

### 1.2 源码与 6 道架构棘轮度量

| 指标 | v0.62 基线 | v0.63 验收 | 变化 |
|---|---:|---:|---:|
| 产品 Python 物理行（`packages/**/*.py`，排除测试） | 35,042（158 文件） | **36,089（167 文件）** | +1,047（`coding/catalog/` 模块化包与安全探针/持久化） |
| 手写 TS / TSX 物理行（排除 `*.test.*` 与 `*.generated.*`） | 39,577（216 文件） | **39,697（218 文件）** | +120（下沉 `useCatalogStore.ts` / `modelCatalog.ts`，精简 `AgentModelPopover`） |
| `config/ratchets/max-lines.baseline` 超限豁免数 | 37 | **37** | 0 新增超限（514 文件，0 报错） |
| `config/ratchets/frontend-boundaries.baseline` | 0 | **0** | 0 `CustomEvent` / 0 热 Map 整表订阅 |
| `config/ratchets/ui-design.baseline` 私有 CSS 硬编码 `#hex` | 0（0 文件） | **0（0 文件）** | 保持清零 |
| 允许私有 `.css` 文件数 | 6 | **6** | 零新增私有 CSS 文件 |
| `check_package_boundaries.py` 违规数 | 0（158 文件） | **0（167 文件）** | 零研究依赖泄漏 |
| OpenAPI 契约漂移 | 0 | **0** | 目录 v2 模型与 `wait_ms`/`agent` 参数严格同步 |

### 1.3 前端分包与懒加载审计（gzip 字节）

| 分包 / 静态闭包 | v0.62 | v0.63 | 说明 |
|---|---:|---:|---|
| HTML 入口静态闭包（`index-DsHRbFK8.js` 链） | 326,180 | **329,197** | +2.95 KiB（零新增 npm 依赖） |
| `BotHome` 静态闭包 | 427,995 | **431,065** | +3.00 KiB；4 个重型模块均未静态引入 |
| `BotHome` 单包 | 100,750 | **100,803** | +53 B |
| `TaskPlanWorkbench`（懒加载） | 19,915 | **19,913** | 保持按需动态加载 |
| `RepoPage`（懒加载） | 12,128 | **12,130** | 保持按需动态加载 |
| `vendor-flow`（懒加载） | 43,055 | **43,055** | 保持按需动态加载 |
| `vendor-elk`（懒加载） | 438,436 | **438,436** | 保持按需动态加载 |

---

## 2. 自动化验证、实机零对话冒烟与双主题视觉验收

### 2.1 最终执行命令与结果

```sh
openspec validate redesign-model-catalog-v063 --strict
python3 scripts/ratchets/run_all.py --prune
python3 scripts/ratchets/run_all.py --require-dist
(cd apps/desktop && npm test && npm run build && npx playwright test)
uv run --frozen --no-group research pytest -m "not research" -ra
uv run --frozen --group research pytest -m research -ra
D=$(mktemp -d) && UV_PROJECT_ENVIRONMENT="$D/clean" uv run --frozen --no-group research pytest tests/test_v063_catalog_probes.py tests/test_v063_catalog_sync_cache.py tests/test_r0_ratchets.py -ra && rm -rf "$D"
git diff --check
```

| 验证项 | 结果 | 备注 |
|---|---|---|
| `openspec validate redesign-model-catalog-v063 --strict` | **valid** | — |
| 架构与 UI 棘轮（`--prune` 与 `--require-dist`） | **均 6/6 通过** | 514 文件、37 豁免、0 边界违规、0 硬编码 `#hex`、OpenAPI 零漂移、四大重包懒加载 |
| 前端生产构建（`npm run build`） | **通过** | `tsc -b` + Vite 生产打包 |
| 前端 Vitest（`npm test`） | **46 文件，263 passed** | 含新增 `useCatalogStore.test.ts`（7）与扩充后的 `composer.test.tsx` / `ThreadComposer.test.tsx` |
| 全量 Playwright E2E（`npx playwright test`） | **29/29 passed** | 覆盖 WS 自动加载、Agent Rail、旧模型折叠、垂直思考力度、会话运行设置；`1440×900` / `1024×680` / `320×680` 双主题 0 px 横向溢出 |
| 产品后端与 MCP（`pytest -m "not research"`） | **420 passed**, 8 deselected（178.10s） | 含新增 `test_v063_catalog_probes.py` 与 `test_v063_catalog_sync_cache.py` |
| 研究组（`pytest -m research`） | **102 passed**, 420 deselected（9.63s） | 零回归 |
| 干净无研究依赖临时 venv | **50 passed**（36 包，17.95s） | 零研究包依赖 |
| `git diff --check` | **通过** | 无空白或冲突标记 |

### 2.2 本机零对话真实探针与持久化复核（零用户消息、隔离临时缓存路径）

- **Codex CLI**（`/opt/homebrew/bin/codex`）：零对话返回账号真实 **9 个模型**（`configured: gpt-6.3-astra / max`，3 个旧模型自动标记 `is_legacy: true`，各档携带真实 CLI 描述），写入临时 SQLite（24 KB）后，模拟重启瞬间水合为 `status=ready, source=cached, models=9, stale=False`。
- **Claude Code**（`/opt/homebrew/bin/claude`）：三请求零对话探针返回 **4 个去重消歧模型**（`opus` 默认、`fable`、`sonnet`、`haiku`，`configured: claude-opus-5-5 / medium`，重名行带 `opus → claude-opus-5-5` 淡灰消歧）；在 macOS 无 `.credentials.json` 场景下自动识别 `verifiable=False`，重启后以 `status=loading` 触发快速重探，杜绝跨账户串显。

### 2.3 双主题实景截图逐屏审查结论（6 张实拍）

复现命令：`cd apps/desktop && MC_CAPTURES=/tmp/mcv063-shots npx playwright test composer-t3 -g 'v0.63'`

1. **Agent Rail 模型选择器（1440×900 深/浅）**：左侧 38px 单色图标栏高亮清晰，无 `精选`/`默认` 冗余徽章与 `<details> 高级选项`，顶部 `跟随 CLI 默认 GPT-6.3-Astra ✓` 与折叠 `更多模型 (2) ›`、底部 `管理本机 Agent...` 视觉层次克制清晰，触发器紧致展示 `</> GPT-6.3-Astra · 默认 ⌄`。
2. **Codex / Antigravity 思考深度菜单（1440×900 深/浅）**：顶部 `思考深度 / GPT-6.3-Astra`，`跟随 CLI (默认 · 中) ✓` 与 4 格渐进强度条 `<EffortBars />` + 中文友好名称 + 1 行语义描述排版工整，暗/浅主题对比度均衡。
3. **工具栏会话运行设置（1024×680 深）**：点击 `...` 打开独立 `会话运行设置` 浮层，整齐容纳 `协议`、`执行位置` 与 `恢复自动`，不干扰日常选模型。
4. **320×680 窄屏模型选择器（深）**：双列 Agent Rail 与模型列表在 320px 宽度下完整贴合容器、文字零截断、横向溢出 0 px。

---

## 3. 隔离 macOS 打包、验签与启动基准

构建与产物完全隔离于 `/Users/linkwind/Code/MemCanvas/apps/desktop/src-tauri/target/model-catalog-v063/release/bundle`（搭配临时目录新构建的 `--onedir` sidecar），未修改 `src-tauri/` 源码、历史打包目录或系统已安装应用。

| 产物 | 体积 | SHA-256 |
|---|---:|---|
| `macos/MemCanvas.app`（内容树摘要） | 50.51 MiB | `c8775c3754a0d58778afcec754c28539b9fefc195191992689a80b14273237bb` |
| `dmg/MemCanvas_0.3.0_aarch64.dmg` | 27.40 MiB | `97f2129128872d6e9a64d2eaabbdd44f317fac1bfaa7b6ad5484ab2f664d1629` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-desktop` | — | `789702e6932c9ee03f83f4325be0f20098e6e06d5d055e0afc7091ad37d75f9f` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-sidecar` | — | `6cf44eb44e904b477856e0f1bfa6b1d52832c47f618b8adfe6f90c1dcccb0bfc` |

- **签名与镜像校验**：原 `.app` 与只读挂载 DMG 后 `ditto` 拷贝的 `.app` 均通过 `codesign --verify --deep --strict --verbose=2`（`valid on disk` / `satisfies its Designated Requirement`，本地 ad hoc 签名，未公证）；`hdiutil verify` 通过；原包与镜像副本的内容树 SHA-256 及双二进制逐字节全等。
- **内置引擎冷/热启动采样**（DMG 副本 `memcanvas-sidecar --sidecar --port 0 --host 127.0.0.1`，独立临时 `HOME` / `CFFIXED_USER_HOME` / `MEMCANVAS_MODEL_CACHE_PATH` 与随机 Bearer Token，6 次全新进程）：

| 耗时（ms，自进程启动计时） | 首次冷启动 | 热 1 | 热 2 | 热 3 | 热 4 | 热 5 | 热启动中位数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `stdout ready` | **901.9** | 400.1 | 400.1 | 398.9 | 400.4 | 397.3 | **400.1** |
| 完成 `/api/health` + `/api/workspace` + `/api/coding-agents/catalog` | **984.8** | 470.1 | 470.5 | 470.9 | 470.2 | 465.8 | **470.2** |

6/6 健康检查、授权工作区及模型目录接口全部返回 HTTP 200，关闭 stdin 后 6/6 以退出码 `0` 干净退出。
