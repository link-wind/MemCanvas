# MemCanvas 桌面设计规范

## v0.4 协作工作台

本节定义 [Bot 主页](../../openspec/changes/agent-first-desktop-workbench/bot-home.html) 的目标样式。功能范围与接入顺序见 [工作台设计](../../openspec/changes/agent-first-desktop-workbench/design.md)，比较示例见 [组件调研](../../docs/desktop-ui-research.html)。自 M5 起，普通打开新项目默认进入 **Bot 主页**，并可在「设置 → 常规 → 默认启动入口」选择独立画布，同时按项目记忆上次页面并优先保留显式深链。旧画布、智能体和文件视图保持可用。

**适用范围**　打开项目进入 Bot 主页，左侧按负责人和会话导航，中间看主对话，右侧切换主页、连接、会话和文件。并排查看由用户主动打开。中栏和独立编辑器共用同一个画布实例、节点色卡与浮动操作区。原生窗口、键盘、焦点恢复、主题和减少动画规则全局共用。

**导航和键盘**　有画布且默认进入 Bot 主页时，历史会话入口展开左侧「所有会话」，画布和文件入口在中栏打开，右侧保留任务。可从目录进入完整会话管理，从画布标签进入完整编辑器。「返回对话」恢复原输入位置。工作台内用 ⌘K 查找会话、⌘⇧K 打开命令面板、⌘, 打开设置。其他平台使用 Ctrl。弹窗先处理 Esc，关闭时恢复焦点。模型目录与连接状态分别反馈，加载中允许输入并保留草稿。

**待处理与派工结果**　右栏「等你处理」在分组前，清空后隐藏。第一行定位任务和执行者，第二行写问题或操作类型。命令参数和工作目录只在原审批处展开。重复显示的请求共用提交状态，普通进度和交付不增加待处理数。派工回执不明时在任务标题下显示核实状态，允许主动查询。仅在可靠地确认记录不存在时重新开放原草案的确认动作。

**在对话中编辑画布**　「目录」暂时将左栏切到画布和节点列表。「详情」暂时将右栏切到节点、Agent 或上下文。默认单击选中、双击编辑，在常规设置中可改为单击显示详情。收起面板还原对应侧栏。返回原对话时恢复草稿和原画布。浏览其他画布时提示回到原画布，防止把另一张画布的内容误发给当前任务。完整编辑器继续保留。

**设置**　⌘, 切换到独立的设置页，键盘焦点移到搜索。保留原工作区尺寸与运行状态，禁止后台响应输入。左侧按「应用」「智能体」「当前项目」分组，顶部提供返回应用和当前分类。⌘F 返回搜索，方向键和回车定位具体控件。Esc 先清空搜索，再返回原操作。分类间保留表单草稿，离开恢复页取消覆盖授权，退出设置不自动保存。

**本机 Agent 与账户**　项目默认工具、可执行文件路径和 Git 漂移检查在「本机 Agent」。设备级登录与用量在「AI 提供商账户」。账户页有独立筛选框，应用搜索不能匹配邮箱或路径。明确区分未检测到、未登录、无法读取和已登录。仅有真实窗口值时显示用量。详见[验收记录](../../openspec/changes/agent-first-desktop-workbench/verification.md#全页设置与本机-agent)。

**协作区颜色**　以下为样稿对照值。工作台和编辑器共享中性灰阶，设置页使用局部蓝灰色阶，沿用系统主题与 `data-theme`。保留节点类型色和 Git 增删色。

| 用途 | 深色 | 浅色 |
| --- | --- | --- |
| 左侧导航 | `#292929` | `#f1f1f2` |
| 主对话 | `#161616` | `#ffffff` |
| 右侧资源 | `#181818` | `#fafafb` |
| 输入区 | `#202020` | `#f8f8f9` |
| 分隔线 | `#303030` | `#e3e3e5` |
| 主要文字 | `#ececec` | `#202025` |
| 次要文字 | `#aaaaaa` | `#626267` |
| 选中行底色 | `#404040` | `#e0e1e4` |

**层级与密度**　沿用 Inter、系统中文字体与 JetBrains Mono。任务行文字 13–14 px，主对话 15 px，代码 12–13 px。侧栏用紧凑列表，正文留足行距。活动标签用下划线，选中行用灰阶底色，键盘焦点另有可见轮廓。待回复、运行、完成、错误分别配图标和文本。保留头像、记忆类型色和 Git 增删标记。调研页的密度切换与状态用色开关仅用于比较。

**组件与行为**　shadcn/ui 采用 Mira 和 Neutral，复杂交互优先用 Base UI，经 `src/components/ui/` 封装。先接 Bot 右键菜单与工具提示。简单选择、原生弹窗、折叠、通知和现有快捷键继续使用项目组件。弹层以触发器最近的原生 dialog 为优先容器，普通页面使用能继承主题的浮层根。Esc 先退出最内层，焦点返回触发器。右键和拖动操作均提供键盘等价入口。

### v0.4 M1–M5 接入记录

[ActionMenu 与 Hint](src/components/ui/ActionMenu.tsx) 参考 shadcn/ui 的 [Base Mira Context Menu](https://ui.shadcn.com/r/styles/base-mira/context-menu.json) 与 [Tooltip](https://ui.shadcn.com/r/styles/base-mira/tooltip.json) 组合结构，按 MIT 许可使用。底层 [Base UI](https://github.com/mui/base-ui) 为 MIT，锁定 `@base-ui/react` 1.10.0。代码按本项目的触发器和操作列表接口编写，没有执行全局主题初始化。保留 [原生 Dialog](src/components/ui/Dialog.tsx) 与 [SelectMenu](src/components/ui/SelectMenu.tsx)。键盘 Shift + F10 从当前行定位菜单并聚焦首个可用项，Esc 先退菜单再退模态框。菜单与提示都优先挂到最近的 dialog。

[协作区样式](src/features/bots/desk.css) 使用系统 color-scheme 和本地语义变量，不覆盖画布节点类型色和 Git 增删色。头像沿用主页样稿自绘的 SVG，默认协调者用企鹅。工具、模型和权限使用实际可选项。用户主动打开详情或并排查看时，右侧任务栏暂时让出空间。状态与计数来自 [同一套选择器](src/features/bots/deskModel.ts)。M2 起已接入目标起草、可编辑分工与依赖确认面板（[TaskPlanWorkbench](src/features/coordination/TaskPlanWorkbench.tsx)）及持久化提问卡（[TaskQuestionnaire](src/features/coordination/TaskQuestionnaire.tsx)）；M3A 在现有 `ResizeHandle` 上实现每工作树独立嵌套分栏（[WorktreeLayout](src/features/repo/WorktreeLayout.tsx)）与离线统一/并排差异阅读器（含纯文本回退与行级锚定反馈）；M3B 在画布按需加载 [ProjectMemoryPanel](src/features/memory/ProjectMemoryPanel.tsx) 以管理模块索引、历史版本对照与结构化记忆候选；M4 增加非执行、非授权的本地事件规则面板（[AutomationRulesSection](src/features/coordination/AutomationRulesSection.tsx)）。最终第三方依赖清单与许可记录见仓库根目录 [NOTICE](../../NOTICE)，验收数据见 [verification.md](../../openspec/changes/agent-first-desktop-workbench/verification.md)。

## 现有画布与共享组件

Every component **must** consume semantic tokens from `src/styles/app.css` (`@theme`) and shared UI primitives from `src/components/ui/`. Ad-hoc hex colors, native browser `<select>` controls, arbitrary border radii, and non-functional metadata copy are forbidden.

### 1. Visual & Interaction Philosophy
- **Functional multi-color spatial indexing**: A 2D architecture & research canvas relies on color for pre-attentive recognition. Balance 16+ functional colors via **Surface Area × Chroma**: 3–5% atmospheric tints on the 4 blueprint swimlanes, 4% tinted index-card paper on the 8 unique node kinds, and crisp high-contrast signal pills for progress/risk/relations.
- **Canvas-first, zero noise**: Every visible text label must serve an active user function. Hide internal IDs, revision counters, zero-state warnings, and healthy status badges; surface alerts only when action is required (offline, code drift, undisclosed caveats).
- **Context-aware single right panel**: No tab bar on the right inspector. Default shows the Agent Copilot; selecting a canvas node transitions cleanly to Node Details & Multimodal Preview (with `← Agent` and `Ask Agent` quick hops, and 500ms debounced autosave).
- **Unified control language**: Never mix native OS `<select>` dropdowns with custom buttons. Use `SelectMenu` (viewport-aware floating popover with keyboard navigation) and `SegmentedControl` for simple choices. Searchable workbench pickers follow the v0.4 rules above.
- **Single source of action**: Each core action (`Add`, `Link`, `Layout`, `Pack`, `Impact`) lives in one unique place — the centered floating pill dock on the canvas.
- **Zero `backdrop-filter` blur**: Preserve 60fps clarity in Tauri WKWebView via crisp `#FFFFFF` panels over `#F6F8FA` cool neutral canvas and multi-layered hairline elevation shadows.

### 2. Locked Tokens & Geometry (`@theme`)
- **Typography** uses locally bundled Inter Variable for UI text and JetBrains Mono Variable for code and technical labels.
- **Surfaces**: `#FFFFFF` primary panels/dialogs, `#F6F8FA` crisp cool neutral canvas, `#F8F9FB` subtle rail/recessed areas, `#F1F3F5` muted hover & segmented tracks, `#E8F1FC` selection tint.
- **Ink (WCAG AA ≥ 5.0:1)**: `#111827` primary, `#4B5563` secondary, `#5C6573` muted & placeholder, `#6F7B8E` muted icons; `#9CA3AF` (`ink-faint`) is strictly decorative.
- **8 Unique Node Kind Index Cards** (zero duplicate hues, each with `card` 4% tint / `bg` header / `border` / `ink` / `accent`): Module Slate Blue (`#2B6CB0`), Capsule Soft Lilac (`#6448B5`), Artifact Sage (`#24805B`), Decision Dusty Rose (`#BE3460`), Evidence Seafoam (`#1C808A`), Claim Olive Moss (`#64821D`), Question Honey Ochre (`#C47313`), Reference Sand Clay (`#B06132`).
- **4 Tinted Blueprint Swimlanes**: Entry Misty Blue (`#EEF3F8`), Core Soft Lilac (`#F2F0F8`), External Warm Sand (`#F7F1EB`), Cross-Cutting Seafoam (`#EEF4F2`).
- **Status & Semantic Channels**: Verified/Diff Added Sage (`#1C6447` on `#E4F3EC`), Building Slate Blue (`#1E4E8C` on `#E4EEFB`), Blocked Dusty Rose (`#9B264B` on `#FBE8EE`), Danger/Drift Crimson (`#9B2226` on `#FDECEB`), Warning/Diff Modified Honey Ochre (`#8F4F08` on `#FDF6E4`), Impact Source Blue (`#1E4E8C`) & Downstream Lilac (`#4E3796`).
- **Elevation**: `shadow-xs` (resting card), `shadow-sm` (hover card / floating pill dock), `shadow-md` (menus / dialogs).
- **Node Cards**: Soft 4% mineral-tinted index cards with matching kind header strip, kind label and icon, crisp progress pill (including Verified & Blocked), readable planned dashed state, flush blue selection ring, and zoom-aware typography (14px title, 12.5px summary). Cards with attachments show a one-line summary.
- **Radii**: `rounded-sm` (6px controls), `rounded-md` (10px cards & menus), `rounded-lg` (12px dialogs), `rounded-full` (floating dock & send button).

### 3. Accessibility & Modern Web Platform Rules
- **Modals** use native `<dialog>` with `showModal()`, `closedby="any"`, and contained overscroll. CSS animates the top-layer entry and exit. WKWebView uses the `data-closing` fallback where discrete transitions are unavailable.
- **Menus (`SelectMenu`)**: Portal top-layer floating surface with edge-flipping, `ArrowUp`/`ArrowDown`/`Home`/`End`/`Escape` navigation, and focus restoration to trigger.
- **Focus** uses a visible `:focus-visible` ring (`2px solid #2563EB`).
- **Motion** uses the shared springs and fast easing in `src/components/ui/motion.ts` for segmented indicators and canvas overlays. `MotionConfig reducedMotion="user"` honors the system preference.
- **Disclosure** uses the shared native `<details>` and `<summary>` primitive, with a rotating chevron and intrinsic-size transitions where supported.
- **Notifications** use Sonner with mineral cards and semantic status or alert roles. The workspace store owns notification lifetime.
- **Auto Layout** briefly animates node positions when motion is enabled. Dragging cancels the transition.
- **Workbench Ergonomics & Spatial Craft**: Resizable left/right panels (`ResizeHandle` with `localStorage` persistence & double-click reset), macOS `Overlay` integrated titlebar (`pl-[76px]` traffic-light clearance), floating canvas timeline pills, contextual `NodeToolbar` & right-click `CanvasContextMenu`, 4-way hover-reveal connection handles (`ConnectionMode.Loose`), marquee multi-select `CanvasBatchToolbar` (one-click sub-canvas capsule compaction), edge-anchored `EdgeRelationPopover`, document-first `NodeInspectorTab` property table, keyboard shortcuts (`N`/`L`/`F`/`[`/`]`/`⌫`/`?`), and bidirectional spatial hover sync across Markdown citations, Context Inspector, Diagnostics, and Node Relations.
- **Dual-Theme OKLCH Palette & View Transitions**: Follows OS `color-scheme` by default (zero-FOUC blocking `<head>` script syncing `<meta name="color-scheme">` and `data-theme`), with a calibrated OKLCH graphite dark palette across all 8 mineral card kinds, 4 swimlanes, edges, and controls. Quick theme switching uses a two-state TopBar toggle (plus explicit 3-state System/Light/Dark control in Settings) with circular `document.startViewTransition` reveal; capsule drill-in and breadcrumb return use stage-scoped spatial zoom View Transitions, all bypassed under `prefers-reduced-motion`.
- **HITL Ghost Diff Preview, Rolling Metrics & 60fps Drag Routing**: Pending Agent graph mutations render translucent dashed Ghost Cards/Edges directly on the canvas with Linear-style conic flowing sheen on live updating targets and crimson dashed outlines on removals, staying live-synced with Edit-in-Place controls inside `ApprovalReviewCard`. Token budgets and impact ratios animate via `@number-flow/react` (`AnimatedNumber` with static tabular fallback). `CanvasBoard` splits semantic edge bundling from geometric handle placement and freezes non-incident edge layouts during drag while `SmartAvoidEdge` avoids unconditional `useNodes()` subscriptions and uses O(1) drag routing on large graphs (≥40 nodes).
