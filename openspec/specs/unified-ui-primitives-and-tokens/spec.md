# unified-ui-primitives-and-tokens Specification

## Purpose
定义 MemCanvas v0.61 的统一前端 UI 原语层、单源纯中性设计 Token 体系、毛玻璃浮层与自动化 UI 样式棘轮门禁，终结多份手写 CSS 与三套色板冲突，使后续界面开发回归组件拼装。

## Requirements

### Requirement: 单源纯中性明暗色板、三层海拔与画布矿物色隔离

全局桌面工作台、对话框与设置页 MUST 共享同一套纯中性单色 Chrome Token（无冷蓝或紫灰偏色跳变），并通过 `color-mix()` 自动派生浅色与深色两套表面、边框、列表悬停与激活态；画布 8 色矿物知识卡片与 Git diff 语义色 SHALL 作为内容焦点完整保留。所有浮层（Popover、菜单、补全框）MUST 统一使用 3 层海拔体系中的毛玻璃浮层 Token（`--floating-surface` + `--floating-border` + `--shadow-floating`），并在 `prefers-reduced-transparency` 下退化为纯色表面。

#### Scenario: 在主工作台、画布与设置页之间切换时色温与视觉层级保持一致

- **WHEN** 用户在明暗任意主题下从 Bot 主工作台切换至项目画布再打开设置页
- **THEN** 导航壳框、主内容卡片、文本层级、边框发丝线与滚动条保持完全一致的中性灰阶与对比度，不再出现设置页蓝紫跳变或三套调色盘割裂

### Requirement: 基于 Base UI 与 CVA 的标准 UI 原语与自动化设计棘轮

前端原语层（`apps/desktop/src/components/ui/`）SHALL 使用 `clsx`、`tailwind-merge`、`class-variance-authority` 与已安装的 `@base-ui/react` 封装基础交互组件（包括按钮、开关、折叠面板、气泡浮层、可拖动分栏与 `SettingsGroup` 设置分组卡片），确保统一的焦点环、无障碍属性与键盘行为。架构检查套件 `scripts/ratchets/run_all.py` MUST 新增 UI 设计棘轮，禁止新增未授权的页面私有 `.css` 文件或在组件/新样式中继续扩散硬编码原始 hex 颜色。

#### Scenario: 运行架构门禁检测出违规的原始颜色或新增私有 CSS

- **WHEN** 开发者在受控前端目录中新增页面私有 `.css` 文件或在非 Token 文件中引入新的硬编码十六进制色值并运行 `scripts/ratchets/run_all.py`
- **THEN** UI 设计棘轮失败并明确指出违规文件与行号，阻止样式债务回潮
