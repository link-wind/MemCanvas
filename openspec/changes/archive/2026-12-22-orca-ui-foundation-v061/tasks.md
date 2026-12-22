## 1. U0：UI 原语基础设施、单源纯中性 Token 与 UI 设计棘轮

- [x] 1.1 在 `apps/desktop` 安装 `clsx`、`tailwind-merge`、`class-variance-authority` 与 `react-resizable-panels`，升级 `apps/desktop/src/components/ui/cn.ts` 与 `Button.tsx`/`IconButton.tsx`/`Badge.tsx`（CVA + `twMerge`），并基于已安装的 `@base-ui/react` 新增 `Switch.tsx`、`Popover.tsx`、`Collapsible.tsx`、`SettingsGroup.tsx` 与 `ResizableShell.tsx`
- [x] 1.2 统一 `apps/desktop/src/styles/app.css` 为单源 Orca 纯中性明暗 Chrome 色板（保留画布 8 色矿物卡片）、3 层毛玻璃海拔 Token（`--floating-surface` / `--floating-border` / `--shadow-floating`）、统一 `.scrollbar-sleek` 滚动条与遵循 `prefers-reduced-motion` 的 `.mc-shimmer` 微光工具类
- [x] 1.3 编写 `docs/UI-STYLEGUIDE.md` 并在 `scripts/ratchets/` 新增第 6 道 UI 设计棘轮 `check_ui_design.py`（接入 `run_all.py`），冻结私有 `.css` 文件集合并拦截新增硬编码 `#hex` 色值

## 2. U1：可拖动三栏壳层、7 项界面冗余减法与对话流精修

- [x] 2.1 基于 `react-resizable-panels` 重构 `BotHome.tsx` 为可拖动、可折叠、双击复位且记忆宽度的三栏 Shell Frame + 圆角主工作区卡片；升级 `DeskTabs.tsx` 为无下划线、无竖线的 Orca Pill Tabs（保留 macOS `76px` 交通灯安全区）
- [x] 2.2 落地 7 项首屏与交互减法：右栏默认收起并精简为「任务 / 文件」两页（去掉重复 Bot 头像、`会话` Tab 与 `连接` Tab）；删除中栏 `.desk-sub`、左栏重复 `.desk-tools` 与静默态底栏冗余文案；左侧栏上提「项目记忆」与「文件与 Git」，Bots 列表无子会话时不再多画 `主对话` 子行；切入画布时自动收起 Bot 右栏并精简顶栏
- [x] 2.3 精修模型浮层与对话流：将 `AgentModelPopover.tsx` 的自定义模型输入收进折叠「高级选项」并去掉常驻「完成」按钮与双层聚焦白框；`TurnWorkingStatus.tsx` 接入 `.mc-shimmer` 微光工作态；`AdoptAnswer.tsx` 收束为紧凑操作样式，统一 `desk.css` / `chat-tokens.css` / `composer.css` 引用单源中性与毛玻璃 Token

## 3. U2：设置页 `SettingsGroup` 卡片化与全量双主题视觉走查

- [x] 3.1 改造 `SettingsPage.tsx`、`AgentAccounts.tsx` 与 `settings.css`：彻底移除独立蓝紫暗色覆盖，改用全局纯中性色板与 `720px` 居中 `SettingsGroup` 圆角发丝边分组卡片 + Base UI `Switch`，保留搜索定位、快捷键与多 CLI 账户功能
- [x] 3.2 新增前端单测与 E2E 断言（覆盖三栏拖动与宽度持久化、右栏默认收起与按需展开、无冗余底栏/重复入口、模型浮层高级选项与设置页无跳色），并同步适配受冗余移除影响的既有 Playwright 选择器

## 4. 验收：双主题实景截图审查、全量回归与隔离 macOS 打包

- [x] 4.1 实拍 1440×900 / 1024×680 明暗双主题（空态主页、活跃对话、模型浮层、展开右栏与拖拽后、画布、设置页）并逐屏按 Orca 评审准则核对视觉层级、对齐、对比度与 0 px 横向溢出
- [x] 4.2 运行全量 6/6 架构与 UI 棘轮（`--prune` 与 `--require-dist`）、产品/干净/研究组 pytest、Vitest、全量 Playwright E2E 与 `openspec validate orca-ui-foundation-v061 --strict`，在隔离目录 `apps/desktop/src-tauri/target/orca-ui-v061` 完成 macOS 打包、验签、启动耗时采样并归档 `verification.md`
