# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

在本地代码仓库里同时管理多个编码 Agent 的开发者。用户负责确认分工、处理需要判断的问题、验收代码，并决定哪些知识留给下一次任务。

## Product Purpose

打开项目，开发者先看到常驻 Bot 的主对话和任务。用自然语言交代目标，协调 Agent 起草分工和依赖，用户确认后并行执行。平时在主对话看回报、做决定，需要比较细节时一键并排查看多个 Agent。每项结果都能追到代码差异、项目结构与当时依据的长期记忆。

## Positioning

MemCanvas 将项目拆成可追溯的模块、决策、约束和证据。Agent 能引用有版本的项目知识，开发者可以检验依据是否过时，选择将哪些结果写回，供下一次协作使用。

## Operating Context

当前产品用 Tauri 和 WebView 承载桌面界面，连接本地 Python 引擎。用户在项目、会话、代码文件、worktree、差异和记忆画布间往返。已有非 Git 和研究型工作区也需要保留浏览与记忆编辑能力。

## Capabilities and Constraints

已有多会话、运行事件与人工审批、受管 worktree、基于画布节点的计划和记忆审核。以上产品目标描述重构方向。任意终端接管、跨项目并行和自动合并均未确立为默认能力。

## Brand Commitments

沿用 MemCanvas 名称。协作以用户选定的 Orca Bot 主页为主要参考。左边找负责人和会话，中间看派工、回报和追问，右边查任务、连接、会话和文件。工作树承载执行环境。T3 Code 仅辅助 Git 差异审查。优先使用用户能直接判断下一步的中文，保留 Git、diff、worktree 等通用术语。

协作区采用黑白灰连续平面、紧凑列表和清晰的文字层级。以 shadcn/ui 的 Mira 密度与 Neutral 灰阶为参考，用 Base UI 补充复杂交互。状态以文字和图标表达，少量颜色帮助定位。保留 Bot 头像、记忆图类型色和 Git 增删色。

## Evidence on Hand

- [v0.4 设计与交付路线](openspec/changes/agent-first-desktop-workbench/design.md) 汇总已定方向、组件取舍和阶段边界。[实施任务](openspec/changes/agent-first-desktop-workbench/tasks.md) 记录进度与放行条件。
- [Bot 主页](openspec/changes/agent-first-desktop-workbench/bot-home.html) 是协作布局和行为基准。[组件调研](docs/desktop-ui-research.html) 用于比较密度、明暗主题和依赖成本。样稿使用模拟数据，隔离测试不代表安装版验收。
- [桌面设计规范](apps/desktop/DESIGN_SYSTEM.md) 区分协作工作台和记忆画布。[旧界面](docs/assets/workbench-showcase.png) 与 [已有三页方案](openspec/changes/three-page-agent-workbench/proposal.md) 记录重构起点。

## Product Principles

- 用户确认分工和依赖后再执行。随时能看见每个 Agent 的边界和阻塞原因。
- 主对话、右栏任务和执行流共用一条决策记录。点任务能回到原消息，回复后各处同步更新。
- 按需进入并排视图和独立工作树，返回恢复标签、分栏、草稿与阅读位置。切换视图不影响派工和进程。
- 将代码集成、执行验收、长期记忆采纳分别记录。
- 根据实际事件展示进度。明确区分已知事实、推断与尚未验证的信息。

## Accessibility & Inclusion

保留全键盘导航、焦点恢复、明暗主题、减少动态效果，以及状态的图标和文字表达。
