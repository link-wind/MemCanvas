## Why

MemCanvas 前端底层技术栈（React 19 + Vite + Tailwind v4 + Zustand + `@base-ui/react` + Tauri 2）与 Orca、T3 Code 高度同代，但历史上缺少统一的 UI 原语层与单一设计 Token：已安装的 `@base-ui/react` 仅被 1 个文件使用，6 份分散的手写 CSS 共累积 3,051 行与 3 套互相冲突的色板（冷蓝灰、纯灰、蓝紫暗色），主工作台三栏不支持拖动，同时在首屏堆叠了 7 类重复或低价值常驻元素（右栏默认占 1/3 屏幕且重复展示头像/会话/连接、左栏与底栏三层横线堆叠、输入框下 `.desk-sub` 重复条、画布双顶栏叠加、模型浮层常驻表单）。每次调整视觉或交互都要跨多份 CSS 翻修，严重拖累产品化迭代。

## What Changes

- **补齐前端 UI 基建与 `@base-ui/react` 原语层**：引入 `clsx`、`tailwind-merge`、`class-variance-authority` 与 `react-resizable-panels`，在 `apps/desktop/src/components/ui/` 中沉淀基于 `@base-ui/react` + CVA 的标准原语（`Button`、`IconButton`、`Popover`、`Switch`、`Collapsible`、`SettingsGroup`、`ResizableShell`），配合单源 Orca 纯中性单色 Token、3 层毛玻璃海拔、精致 `.scrollbar-sleek` 滚动条与 `.mc-shimmer` 微光工作态（完整保留画布 8 色矿物卡片）。
- **可拖动三栏统一壳层与 7 项界面减法**：主工作台三栏全部支持流畅鼠标/键盘拖动、双击复位与宽度持久化；落地 Orca 风格 Shell Frame + 圆角主工作区卡片 + 无下划线 Pill Tabs；右栏默认收起并砍掉重复 Bot 头像/`会话`/`连接` Tab，仅保留任务与变更；删除 `.desk-sub` 冗余条、左栏重复 `.desk-tools`、常驻「引擎已连接」与重复右下角品牌字；Bot 无子会话时不再多画 `主对话` 子条；精简模型 Popover（自定义模型收进高级选项）与画布双顶栏；将「采纳为项目记忆」收束至回复操作行并为执行态状态行接入微光 Shimmer。
- **设置页 `SettingsGroup` 卡片化与第 6 道 UI 设计棘轮**：移除 `settings.css` 独立蓝紫配色，改用统一中性色板与 `720px` 居中 `SettingsGroup` 圆角发丝边分组卡片；沉淀 `docs/UI-STYLEGUIDE.md`，并在 `scripts/ratchets/run_all.py` 中新增第 6 道 UI 设计棘轮，禁止新增页面私有 CSS 文件或未经批准的原始 hex 泄漏。

## Capabilities

### New Capabilities

- `unified-ui-primitives-and-tokens`: 基于 `@base-ui/react` + CVA + `tailwind-merge` 的统一 UI 原语库、单源 Orca 纯中性明暗色板（保留画布 8 色矿物卡）、三层毛玻璃海拔、精致滚动条与自动化 UI 设计棘轮门禁。
- `resizable-quiet-workbench-shell`: 基于 `react-resizable-panels` 的可拖动/可折叠/持久化三栏 Shell Frame 壳层、圆角主工作区卡片、无下划线胶囊标签、7 项界面冗余减法、微光工作态与 `SettingsGroup` 卡片化设置页。

### Modified Capabilities

（无既有能力行为破坏；全部既有业务工作流、快捷键与协作链路均保持完整可达。）

## Impact

- 仅涉及前端桌面层（`apps/desktop/`）、架构棘轮（`scripts/ratchets/`、`config/ratchets/`）与设计规范文档（`docs/UI-STYLEGUIDE.md`）；**零后端逻辑改动、零 SQLite 结构变更、零 OpenAPI 破坏**。
- 同步更新受移除冗余元素影响的 Playwright 选择器（保持全部功能覆盖不减），新增三栏拖动/持久化与冗余减法回归测试，并在明/暗双主题 1440/1024/320 视口实拍走查后完成隔离 macOS 打包验证。
