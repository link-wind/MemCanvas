## Context

- MemCanvas v0.6 / v0.7 已经完成了后端模块化、多 CLI 目录、排队/插话引擎与 Orca 级底部对话框；但在 UI 基础设施与信息架构层面仍留存 3,051 行分散手写 CSS、3 套割裂调色盘、仅 1 处使用 `@base-ui/react`、不可拖动的三栏，以及首屏 7 类重复/常驻噪音元素。
- 对比 Orca（`radix-ui` + `CVA` + `tailwind-merge` + 单源 `main.css` + Shell Frame + Pill Tabs + `@shadcn/lint`）与 T3 Code（`@base-ui/react` + `CVA` + `react-resizable-panels` + 单源 Token），MemCanvas 无需推倒重写业务，只需补齐标准 UI 原语层、统一中性 Token 与可拖动三栏壳层，即可彻底消除后续 UI 迭代的样式泥潭。

## Goals / Non-Goals

**Goals**
1. 引入 `clsx`、`tailwind-merge`、`class-variance-authority`、`react-resizable-panels`，在 `apps/desktop/src/components/ui/` 中充分利用已安装的 `@base-ui/react` 构建标准原语（`cn`、`Button`、`IconButton`、`Popover`、`Switch`、`Collapsible`、`SettingsGroup`、`ResizableShell`）。
2. 将 `app.css`、`desk.css`、`chat-tokens.css`、`composer.css`、`settings.css` 统一到单源 Orca 纯中性单色 Token（含 3 层海拔、毛玻璃浮层、`.scrollbar-sleek`、`.mc-shimmer`），完整保留画布 8 色矿物知识卡片。
3. 使用 `react-resizable-panels` 重构主工作台三栏为可拖动、可折叠、双击复位且持久化宽度的 Shell Frame + 圆角主工作区卡片 + Pill Tabs，并落地 7 项首屏减法（右栏默认收起并去重、删 `.desk-sub` 与多余底栏、左栏核心入口上提、Bot 无子会话去 `主对话`、精简模型 Popover、合并画布双顶栏、回复操作行收束「采纳为项目记忆」）。
4. 改造设置页为 `720px` 居中 `SettingsGroup` 卡片分组并彻底移除独立蓝紫调色盘。
5. 新增第 6 道 UI 设计棘轮 `scripts/ratchets/check_ui_design.py`，并编写 `docs/UI-STYLEGUIDE.md`。

**Non-Goals**
- 不修改任何 Python 后端代码、SQLite Schema、OpenAPI 契约或 `src-tauri/` 原生代码。
- 不替换 React Flow / ELK 知识图谱画布引擎，也不改变画布 8 色矿物节点语义。
- 不删除任何既有业务功能（如协作任务、并排分屏、独立会话、工作树审查、设置项），仅清除重复入口与默认常驻噪音。

## Decisions

### D1. 以已安装的 `@base-ui/react` + `CVA` + `tailwind-merge` 补齐原语层（不引入 Radix 双重依赖）
- MemCanvas 已安装 `@base-ui/react@1.10.0`（与 T3 Code 完全一致），无需再同时引入 `radix-ui`。
- `cn.ts` 升级为 `twMerge(clsx(...inputs))`；`Button`、`IconButton`、`Badge`、`Switch`、`Popover`、`Collapsible`、`SettingsGroup` 统一使用 CVA + Base UI 原语导出，并保留所有既有 props 签名向后兼容。

### D2. 单源纯中性单色 Token 体系
- 在 `apps/desktop/src/styles/app.css` 统一定义纯中性明/暗 Chrome 基底：
  - 浅色：`--shell-frame: #f5f5f5`、`--color-surface: #ffffff`、`--color-surface-subtle: #f7f7f8`、`--color-surface-muted: #efefef`、`--color-border-subtle: #eaeaea`、`--color-border-default: #e2e2e2`、`--color-ink-primary: #0a0a0a`、`--color-ink-secondary: #525252`、`--color-ink-muted: #696969`；
  - 深色：`--shell-frame: #161617`、`--color-surface: #111112`、`--color-surface-subtle: #19191b`、`--color-surface-muted: #242426`、`--color-border-subtle: rgb(255 255 255 / 0.07)`、`--color-border-default: rgb(255 255 255 / 0.11)`、`--color-ink-primary: #f0f0f0`、`--color-ink-secondary: #b5b5b8`、`--color-ink-muted: #8c8c91`。
- 统一定义 3 层海拔与毛玻璃浮层（`--floating-surface`、`--floating-border`、`--menu-separator`、`--shadow-floating`）、统一 `.scrollbar-sleek` 与 `.mc-shimmer`（`prefers-reduced-motion: reduce` 自动降级静止）。
- 彻底删除 `desk.css` 与 `settings.css` 中独立覆盖的私房色板，保留画布 8 色矿物卡片与 4 泳道语义色。

### D3. 基于 `react-resizable-panels` 的可拖动三栏壳层与 7 项减法
- 在 `BotHome.tsx` 中以 `react-resizable-panels` 组织主工作台三栏（左导航栏、中央圆角工作区卡片、右辅助面板），并持久化左/右栏尺寸到 `localStorage`，支持拖拽微调与双击分隔线恢复默认宽度；分隔线平时 1px 隐形发丝，悬停/拖拽呈现克制高亮（隐藏宽抓取热区不占视觉宽度）。
- 右侧栏状态默认 `false`（收起）；当用户显式点击右上角切换按钮（或通过 `]` 快捷键 / 点击任务跳转）时展开；进入画布工具时自动收起右栏避免无关面板占位。
- 右栏只保留两个高频辅助视图：`任务（Tasks）`（含「等你处理」、任务分组、快捷起草入口与本地自动化规则）与 `文件（Files & Changes）`（工作树与脏文件）；彻底移除重复的 Bot 大头像卡、`会话` Tab 与 `连接` Tab。
- 左侧栏精简为：顶部品牌/折叠按钮 → 唯一 `ProjectPicker` → 搜索框（含 `⌘K` 提示）→ 核心视图（`项目记忆`、`文件与 Git`、`任务`、`所有会话` 紧凑呈现）→ `Bots`（点击直达主对话，仅当存在关联/并行子会话时才渲染子列表）→ `独立会话` → 底部**唯一一行**设置 + 主题按钮。
- 中栏移除 `.desk-sub`；顶栏改造为无竖线、无底粗线的 Pill Tabs；底部仅在存在运行中任务或断线重连时呈现紧凑状态提示（正常连接态保持静默，消灭三层底栏堆叠）。

### D4. 模型 Popover 瘦身与对话流微光打磨
- `AgentModelPopover` 将自定义模型输入框折叠到 `▸ 高级选项` 内，搜索无匹配时可直接一键采用输入值；点选模型或推理力度即时生效并关闭，移除常驻满宽「完成」按钮；修复搜索框双层白边。
- `TurnWorkingStatus` 在 `running` 态应用 `.mc-shimmer`；`AdoptAnswer` 收束为带轻图标的紧凑胶囊按钮，与消息操作栏节奏对齐。

### D5. 第 6 道 UI 设计棘轮 (`scripts/ratchets/check_ui_design.py`)
- 冻结当前已有 `.css` 文件白名单（禁止任何新增页面级私有 `.css` 文件）；
- 扫描非白名单 `.tsx`/`.ts`/`.css` 文件中的硬编码 `#hex` 色值（允许 `app.css` Token 定义与 SVG/图表/测试文件），并用基线 `config/ratchets/ui-design.baseline` 锁定零增长、支持 `--prune` 收紧。

## Risks / Trade-offs

- **既有 E2E 选择器适配**：部分旧测试（如 `bot-home.spec.ts`、`m2-coordination.spec.ts`）依赖默认展开的右栏或 `.desk-sub` 中的「并排查看」按钮。
  - **缓解**：所有功能入口仍在 1-2 次点击内保持完整（如顶栏「并排查看」、右栏切换按钮、左栏「项目记忆」），仅更新测试中指向已删除冗余条的定位器，绝不削弱任何功能断言。
- **拖拽库在 jsdom/窄视口下的表现**：`react-resizable-panels` 在 320px/1024px 视口下需设置合理的最小百分比或像素下限并确保无横向溢出。
  - **缓解**：使用像素/百分比受控约束（左栏 18%–30% / min 210px，右栏 22%–36% / min 260px，中栏 min 320px），并在 320/1024/1440 明暗视口下实测 `scrollWidth <= innerWidth`。
