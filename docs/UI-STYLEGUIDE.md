# MemCanvas UI Style Guide

借鉴 Orca 与 T3 Code 沉淀的 MemCanvas 前端视觉与交互规范。所有 Token 的唯一真源在 `apps/desktop/src/styles/app.css`，所有共享交互原语在 `apps/desktop/src/components/ui/`，并由第 6 道架构门禁 `scripts/ratchets/check_ui_design.py` 强制守护。

## 1. 核心原则：Monochrome & Quiet

- **单色静谧框架**：壳框（`--shell-frame`）、表面（`--color-surface`）、发丝边（`--color-border-subtle/default`）和文字采用纯粹中性灰阶，不引入冷蓝或紫灰偏色，也不允许局部页面自建私有调色盘。
- **色彩只服务于信息与状态**：MemCanvas 的 8 色矿物知识图谱卡片、Git 变更红绿、运行/待审批提示与危险操作是全场色彩主角；Chrome 主动后退。
- **使用 `color-mix()` 派生浅深色**：所有悬停、胶囊激活、微阴影与半透明状态通过 `color-mix(in srgb, var(--token) N%, ...)` 派生，严禁在业务组件中写死原始 `#hex` 色值。

## 2. 壳层、圆角卡片与三栏布局

- **唯一可拖动三栏壳层**：使用 `ResizablePaneShell`（基于 `react-resizable-panels`），左栏、中栏、右栏支持拖拽、键盘微调、双击分隔线复位与宽度持久化；右侧栏默认收起，只在存在待人工处理事项或用户主动展开时出现。
- **Shell Frame + 圆角主卡片**：左右侧栏与外壳共享 `--shell-frame`，中央工作区以 `--shell-card-radius`（10px）+ 1px 发丝边卡片浮起。
- **Pill Tabs**：顶栏采用轻量圆角胶囊标签（无直角竖线、无 2px 粗下划线），保留 macOS 交通灯 `76px` 安全留白。
- **静默底栏与单一入口**：同一屏幕内不重复展示项目名、当前 Bot、并排查看或画布入口；引擎正常连接时保持静默，仅在运行中或连接异常时呈现紧凑状态。

## 3. 原语库与海拔层级

- 新界面必须优先组合 `apps/desktop/src/components/ui/` 原语（`Button`、`IconButton`、`Badge`、`Switch`、`Popover`、`Collapsible`、`SettingsGroup`、`SettingsRow`、`ResizablePaneShell`、`Dialog`、`SelectMenu`、`ActionMenu`），基于 `@base-ui/react` + `CVA` + `tailwind-merge` 实现，**禁止新增页面私有 `.css` 文件**。
- **严格 3 层海拔**：
  1. `1px` 发丝边默认面（绝大多数容器与行）；
  2. `shadow-xs` + 发丝边（按钮、嵌入式卡片）；
  3. `.mc-glass-popover`（`--floating-surface` + `backdrop-filter: blur(12px)` + `--floating-border` + `--shadow-floating`，自动遵守 `prefers-reduced-transparency`）。

## 4. 动效、微光与无障碍

- 执行中状态行（`TurnWorkingStatus`）使用 `.mc-shimmer` 柔和微光扫动，在 `prefers-reduced-motion: reduce` 下自动退化为静止文本。
- 全应用统一 `.scrollbar-sleek` 细轨透明滚动条；所有按钮、列表行、输入控件保持单层清晰 `:focus-visible` 焦点环；取消/关闭/忽略按钮一律使用安静 `ghost` 样式。
