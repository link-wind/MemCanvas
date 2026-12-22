# MemCanvas v0.61 验收记录

2026-12-21 · macOS arm64 · `orca-ui-foundation-v061` · U0–U2 与验收（1.1–4.2 全部完成）

验收对象为当前工作树（基于 v0.7 提交 `5fa5e4d`，包含前端标准 UI 原语地基、单源 Orca 纯中性明暗 Chrome 色板、第 6 道 UI 设计棘轮、`react-resizable-panels` 可拖动三栏壳层、7 项首屏冗余减法、设置页 `SettingsGroup` 卡片化与实景双主题视觉验收）。版本号沿用仓库 `0.3.0`，`v0.61` 为本次前端地基与界面迭代代号。未修改任何 Python 业务代码、SQLite 表结构、OpenAPI 契约或 `src-tauri/` 源码；未提交或推送 Git，未替换 `/Applications/MemCanvas.app`，未触碰历史打包目录或用户个人工作区。

---

## 1. 交付范围与架构度量

### 1.1 四阶段交付摘要

| 阶段 | 任务 | 核心交付 |
|---|---|---|
| **U0** | 1.1–1.3 | 安装 `clsx`、`tailwind-merge`、`class-variance-authority` 与 `react-resizable-panels`；升级 `components/ui/{cn,Button,IconButton,Badge}` 为 CVA + `twMerge`；基于 `@base-ui/react` 新增 `Switch.tsx`、`Popover.tsx`、`Collapsible.tsx`、`SettingsGroup.tsx` 与 `ResizableShell.tsx`；统一 `styles/app.css` 单源 Orca 纯中性明暗 Chrome（保留 8 色矿物画布卡片）、3 层毛玻璃海拔、`.scrollbar-sleek` 与 `.mc-shimmer`；编写 `docs/UI-STYLEGUIDE.md` 并接入第 6 道 UI 棘轮 `scripts/ratchets/check_ui_design.py` |
| **U1** | 2.1–2.3 | `BotHome.tsx` 接入 `ResizablePaneShell`（左右两栏支持拖动、键盘调宽、双击复位与跨重载/跨开关像素持久化）+ 圆角主工作区卡片；`DeskTabs.tsx` 升级为无下划线/无竖线 Orca Pill Tabs（保留 macOS `76px` 安全区）；落地 7 项减法（右栏默认收起并精简为「任务 / 文件」且去掉重复大头像/`会话`/`连接` Tab；删除 `.desk-sub`、左栏重复 `.desk-tools` 与静默底栏；左栏上提「项目记忆」「文件与 Git」且无子会话时隐藏冗余 `主对话` 行；切入画布/Git 时自动隐藏 Bot 右栏）；`AgentModelPopover` 将自定义模型收入折叠「高级选项」并去掉常驻「完成」按钮与双层聚焦白框；`TurnWorkingStatus` 接入 `.mc-shimmer`、`AdoptAnswer` 紧凑化；清空 `desk.css` / `chat-tokens.css` / `composer.css` 全部硬编码 `#hex` |
| **U2** | 3.1–3.2 | 彻底移除 `settings.css` 31 处独立蓝紫暗色覆盖并切换 `720px` 居中列宽；拆分 `SettingsPanes.tsx`（使 `SettingsPage.tsx` 退出超限基线），将设置页全面卡片化为 `SettingsGroup` + `SettingsRow` + Base UI `Switch`；新增 `uiPrimitives.test.tsx`（6 项单测）与 `e2e/ui-shell.spec.ts`（三栏拖拽/持久化/双击复位、7 项减法、模型浮层与设置页同源表面验证） |
| **验收** | 4.1–4.2 | 实拍 8 张 1440×900 / 1024×680 明暗双主题截图并逐屏审查（现场发现并修复暗色下未开启 `Switch` 对比度错觉后复拍确认）；6/6 架构与 UI 棘轮、全量单测、全量 Playwright E2E、全量产品/干净/研究组 pytest 与隔离 macOS `.app`/`.dmg` 验签及冷热启动采样全绿 |

### 1.2 源码与 6 道架构棘轮度量

| 指标 | v0.7 基线 | v0.61 验收 | 变化 |
|---|---:|---:|---:|
| 产品 Python 物理行（`packages/**/*.py`，排除测试） | 34,641（156 文件） | **34,641（156 文件）** | **0**（零后端改动） |
| 手写 TS / TSX 物理行（排除 `*.test.*` 与 `*.generated.*`） | 37,608（203 文件） | **38,085（209 文件）** | +477（新增 6 个标准 UI 原语与拆出的 `SettingsPanes.tsx`） |
| `config/ratchets/max-lines.baseline` 超限豁免数 | 38 | **37** | **−1**（`SettingsPage.tsx` 退出基线） |
| `config/ratchets/frontend-boundaries.baseline` | 0 | **0** | 0 `CustomEvent` / 0 热 Map 整表订阅 |
| `config/ratchets/ui-design.baseline` 私有 CSS 硬编码 `#hex` | 68（4 文件） | **0（0 文件）** | **−68（清零）** |
| 允许私有 `.css` 文件数 | 6 | **6** | 零新增私有 CSS 文件 |
| `check_package_boundaries.py` 违规数 | 0（156 文件） | **0（156 文件）** | 零研究依赖泄漏 |
| OpenAPI 契约漂移 | 0 | **0** | 127 路径 / 145 操作 / 281 Schema 同步 |

### 1.3 前端分包与懒加载审计（gzip 字节）

| 分包 / 静态闭包 | v0.7 | v0.61 | 说明 |
|---|---:|---:|---|
| HTML 入口静态闭包（`index-GYdE5cbn.js` 链） | 302,118 | 319,658 | 引入 `react-resizable-panels`、`clsx`/`tailwind-merge`/`cva` 与 Base UI 原语；4 个重包均未静态引入 |
| `BotHome` 静态闭包 | 390,491 | 423,499 | 4 个重型模块均未静态引入 |
| `BotHome` 单包 | 85,222 | 100,687 | 含三栏 `ResizablePaneShell` |
| `TaskPlanWorkbench`（懒加载） | 19,940 | 19,943 | 保持按需动态加载 |
| `RepoPage`（懒加载） | 12,147 | 12,147 | 保持按需动态加载 |
| `vendor-flow`（懒加载） | 43,055 | 43,055 | 保持按需动态加载 |
| `vendor-elk`（懒加载） | 438,436 | 438,436 | 保持按需动态加载 |

---

## 2. 自动化验证与双主题视觉审查

### 2.1 最终执行命令与结果

```sh
python3 scripts/ratchets/run_all.py --prune
python3 scripts/ratchets/run_all.py --require-dist
openspec validate orca-ui-foundation-v061 --strict
(cd apps/desktop && npm run build && npm test && npx playwright test --reporter=list)
uv run --frozen --no-group research pytest tests/test_r0_ratchets.py -ra
D=$(mktemp -d) && UV_PROJECT_ENVIRONMENT="$D/clean" uv run --frozen --no-group research pytest -m "not research" -ra && rm -rf "$D"
uv run --frozen --group research pytest -m research -ra
git diff --check
```

| 验证项 | 结果 | 备注 |
|---|---|---|
| 架构与 UI 棘轮（`--prune` 与 `--require-dist`） | **均 6/6 通过** | 488 文件、37 豁免、0 边界违规、0 硬编码 `#hex`、OpenAPI 零漂移、四大重包懒加载 |
| `openspec validate orca-ui-foundation-v061 --strict` | **valid** | — |
| 前端生产构建（`npm run build`） | **通过** | `tsc -b` + Vite 2,948 模块 |
| 前端 Vitest（`npm test`） | **45 文件，237 passed** | 含新增 `uiPrimitives.test.tsx`（6） |
| 全量 Playwright E2E（`npx playwright test`） | **27/27 passed**（2.1m） | 含新增 `ui-shell.spec.ts`；1440×900 / 1024×680 / 320×680 明暗双主题 0 px 溢出 |
| 棘轮自测（`tests/test_r0_ratchets.py`） | **8 passed** | 含新增 `test_ui_design_ratchet_blocks_new_css_and_raw_hex` |
| 独立干净无研究依赖环境（`pytest -m "not research"`） | **374 passed**, 8 deselected（174.39s） | 零后端回归 |
| 研究组（`pytest -m research`） | **102 passed**, 374 deselected（11.40s） | 零回归 |
| `git diff --check` | **通过** | 无空白/冲突标记 |

### 2.2 双主题实景截图逐屏审查结论（8 张实拍）

通过真实本机 Chrome（`channel: "chrome"`）在 1440×900 与 1024×680 实拍并逐张目视审查：
1. **暗色/浅色空态主页（1440×900）**：纯中性 Orca Shell Frame（`#18181a` / `#f4f4f5`）+ 圆角主工作区卡片（`#121213` / `#ffffff`）；无下划线 Pill Tabs；右栏默认收起；无 `.desk-sub`、无静默底栏、无重复 `.desk-tools`、无多余 `主对话` 子行。
2. **活跃对话与精简模型浮层（暗色 1440×900）**：毛玻璃浮层层级清晰，搜索框单层聚焦无双白框，自定义模型收进折叠「高级选项」，无常驻「完成」按钮；`采纳为项目记忆` 带图标紧凑对齐。
3. **三栏展开与拖拽后（暗色 1440×900 & 浅色 1024×680）**：左栏拉宽与右栏拉宽流畅、无错位，右栏仅保留「任务 / 文件」与单行 Bot 摘要（无重复大头像），1024×680 三栏展开时输入框自动折叠为紧凑模式且 0 px 溢出。
4. **项目记忆画布（暗色 1440×900）**：自动收起 Bot 右栏，8 色矿物卡片在纯中性壳层中对比鲜明、信息层级聚焦。
5. **设置页（暗色常规页 & 浅色本机 Agent 页 1440×900）**：与主工作区表面色完全一致（彻底消除蓝紫跳色），`720px` 居中 `SettingsGroup` 分组卡片整洁克制；**实拍审查中现场捕获暗色模式下未开启 `Switch` 的黑圆错觉问题**，补充 `--switch-track-off` / `--switch-thumb-off` 语义 Token 并复拍验证 ON/OFF 双态高对比度清晰可辨。

---

## 3. 隔离 macOS 打包、验签与启动基准

构建与产物完全隔离于 `/Users/linkwind/Code/MemCanvas/apps/desktop/src-tauri/target/orca-ui-v061/release/bundle`（搭配隔离目录新构建的 `--onedir` sidecar），未修改 `src-tauri/` 源码、历史打包目录或系统已安装应用。

| 产物 | 体积 | SHA-256 |
|---|---:|---|
| `macos/MemCanvas.app`（内容树摘要） | 50.46 MiB | `1f5d268e6a462f486d4d041edb6e28c1311639e015fa1b238b063ed73c535ee9` |
| `dmg/MemCanvas_0.3.0_aarch64.dmg` | 27.35 MiB | `b219401d9529115475afa3c81242881b7fafab430e4794ea15dfe7ae0cd891a2` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-desktop` | — | `b333cbd2c5b97d575c308215c09ac03b219eb218d65be0d579ac9acddb07708d` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-sidecar` | — | `112c1a37be82b77c5b8d60ebd8ecf5e916b6c048fba1cecdb2106171898a51d7` |

- **签名与镜像校验**：原 `.app` 与只读挂载 DMG 后 `ditto` 拷贝的 `.app` 均通过 `codesign --verify --deep --strict --verbose=2`（`valid on disk` / `satisfies its Designated Requirement`，ad hoc 本地签名，未公证）；`hdiutil verify` 返回 `VALID`；原包与镜像副本的内容树 SHA-256 与双二进制逐字节全等。
- **内置引擎冷/热启动采样**（DMG 副本 `memcanvas-sidecar --sidecar --port 0 --host 127.0.0.1`，独立临时 `HOME` / `CFFIXED_USER_HOME` 与随机 Bearer Token，6 次全新进程）：

| 耗时（ms，自进程启动计时） | 首次冷启动 | 热 1 | 热 2 | 热 3 | 热 4 | 热 5 | 热启动中位数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `stdout ready` | **926.8** | 431.7 | 479.6 | 413.0 | 430.4 | 413.8 | **430.4** |
| 完成 `/api/health` + 授权 `/api/workspace` | **1011.1** | 503.8 | 583.9 | 482.9 | 502.7 | 491.6 | **502.7** |

6/6 健康检查与授权工作区请求返回 HTTP 200（路径隔离于临时 `HOME`），关闭 stdin 后 6/6 以退出码 `0` 干净退出。
