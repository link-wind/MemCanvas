# Orca AI 对话与多 CLI 架构深度学习笔记（v0.7 设计输入）

> 源码参考：`/Users/linkwind/Code/orca`（2026-12-21 实测扫描）
> 聚焦范围：**底部对话框（Composer）交互系统**、**对话流与停靠交互区（Native Chat Surface）**、**多本机 CLI 深度适配（Codex / Claude Code / Gemini / ACP）**。

---

## 1. 底部对话框（Composer）是如何设计的

Orca 把对话框视为「整套对话停靠区（Dock）的核心」而非孤立的 `<textarea>`（见 `src/renderer/src/components/native-chat/composer/AGENTS.md`）。

### 1.1 上下堆叠秩序（从上到下共享左右边缘）

1. **Transcript + Find Bar + Jump to Latest**：对话正文；用户向上滚动时停止强制贴底并浮出「回到底部」。
2. **Docked Prompt Card（`NativeChatStructuredPromptCard.tsx`）**：当当前会话触发工具审批或结构化提问时，交互卡片直接停靠在底部输入区（可折叠为单行 Strip 方便回看对话，避免在长对话流里上下翻找按钮）。
3. **Composer Tray Stack（`NativeChatComposerTrayStack.tsx`）**：紧贴对话框上沿的统一托盘，容纳：
   - 活动工作者/任务进度条；
   - **排队消息列表（`queue/NativeChatQueuedMessageList.tsx`）**：Agent 运行中用户继续发出的消息按 FIFO 排队展示，支持行内编辑、立即插队（Send Now）与删除。
4. **浮动补全菜单（`NativeChatComposerMenus.tsx`）**：键入 `/` 或 `@` 直接在输入框正上方浮出键盘可控菜单（`↑/↓/Tab/Enter/Esc`），不弹出打断节奏的居中模态 `<Dialog>`。
5. **Composer Card（`NativeChatComposerField.tsx` + `NativeChatComposerActions.tsx`）**：
   - 上部：引用/批注芯片条 + 附件预览行 + 自动伸缩输入区（`min-h` 到容器高度上限 `cqh`）；
   - 下部：单行工具栏（`NativeChatComposerToolbar.tsx`）。

### 1.2 工具栏布局与响应式优先级折叠

`NativeChatComposerToolbar.tsx` 使用 `ResizeObserver` + `priority` 优先级表管理窄窗（320px/390px/720px，含双分屏场景）：

- **左侧控件**：`+`（附加文件/引用，priority 6）→ **权限模式胶囊**（图标 + 描述性 Radio 菜单，priority 5，运行中仍可预约下一回合权限）→ 当前激活的 Plan/Goal 芯片（priority 4）。
- **右侧控件**：**统一 Agent / 模型 / 推理力度内联 Popover 切换器**（无 priority，始终与发送键并排常驻）→ **上下文用量环**（priority 0，悬停 150ms / 点击弹出用量明细卡片，绝不抢输入框焦点）→ **单一圆形主操作按钮**。
- **狭窄空间降级**：先进入 `data-compact` 隐藏文字标签保留图标；仍放不下则按 `priority` 从低到高收入 `...` 溢出 Popover，永不挤压发送按钮或出现横向溢出。

### 1.3 运行中主按钮与 Queue / Steer 状态机（`native-chat-composer-send-state.ts`）

- **运行中 + 输入框为空** → 主按钮为 **Stop**（方形图标，且忽略 `event.detail > 1` 防止双击 Send 误停新回合）。
- **运行中 + 输入框有内容** → 主按钮平滑切换为 **Send**（`Enter` 发送不锁死输入）：
  - 默认入队（Queue）至托盘栈，回合结束自动按序派发；
  - 支持插话的执行器（Codex App Server / Claude 双向流）按住 `Cmd/Ctrl` 实时预览 **Steer**（`CornerDownRight` 图标）或 **Queue**（`ListEnd` 图标）；
  - `Esc` 始终作为停止当前运行的快捷键。
- **焦点与 IME 保护**：
  - 工具栏按钮统一 `onMouseDown={(e) => e.preventDefault()}`，点击发送或上下文环不会把焦点丢到 `<body>`；
  - Popover 选完模型/权限后通过 `useNativeChatPickerFocusReturn` 自动归还焦点到输入框；
  - 中文/日文输入法组合期间（IME composition）严格锁定 `Enter`，避免误发送或异步清空草稿时吞字。

---

## 2. 对话流（Conversation Stream）的关键体验细节

- **实时计时与可折叠过程（`NativeChatWorkingStatus.tsx`）**：
  - 使用 `tabular-nums` 等宽数字避免每秒跳动重排：`Working for 12s` → 回合结束收敛为可点击的 `Worked for 18s ›` / `Interrupted after 4s` / `Failed after 9s`，默认收起思考与工具细节，点击即展开。
- **按实体 ID 精准订阅**：流式 delta 仅重绘当前活跃回合行，空闲会话和侧边栏 0 次重渲染（MemCanvas v0.6 R3 已奠基 `keyed.ts`）。

---

## 3. 多本机 CLI 后端适配（P1 核心借鉴）

| CLI | Orca 的做法 | MemCanvas v0.6 现状 | v0.7 升级策略 |
|---|---|---|---|
| **Codex** | App Server + `model/list` + `reasoningEffort` + 实时 `steer` + 账户/额度读取 | 已有 `codex_app_server.py` 审批/提问/steer/账户，缺实时模型与力度目录 | 补齐 `model/list` + `reasoningEffort` 目录发现与参数透传，暴露给内联 Popover 与每 Bot/子任务配置 |
| **Claude Code** | 双向 `stream-json` 控制协议（工具审批、提问、实时中断、切换模型/权限、`supportedModels`、`contextUsage`） | 目前是单向 `-p --output-format stream-json`，无运行中审批/提问/插话 | 新增 `claude_session.py` 双向控制协议会话，支持审批/提问/中断与上下文用量，旧版或异常时确定性降级至单向 `stream-json` |
| **Gemini CLI** | `gemini --acp --approval-mode default` + `NO_BROWSER=true` + ACP 权限/恢复 + OAuth 登录 URL 识别（`gemini-acp-launch-spec.ts`） | 仅支持只读 `--approval-mode plan` 且藏在 `MEMCANVAS_GEMINI_BIN` 后 | 升格为一等自动探测方言，采用 `--acp --approval-mode default` + `NO_BROWSER=true` 接入现有 ACP 通道，支持读写审批、恢复与未登录提示 |
| **模型目录（`AgentModelCatalog`）** | 按 Agent/账户缓存已发现模型 + 支持的 `effort` 列表，打开 Popover 按需刷新，支持自定义模型 | 无统一模型目录，仅手填字符串输入框 | 新增 `coding/catalog.py` 缓存探测 + 精选回退 + 手动刷新接口，统一驱动对话框 Popover 与协作计划编排 |

---

## 4. 裁剪原则（面向 MemCanvas，不照搬冗余复杂度）

- **不搬运**：终端 PTY 双轨发送、语音听写（Dictation）、Slack 镜像、远端 SSH/WSL 托管主机、移动端配对审批、云端提示词推荐（每次请求烧额外 token）。
- **重点吸收**：内联 Popover 选项栏、优先级折叠工具栏、Queue/Steer 状态机与托盘栈、内联 `/` & `@` 补全、停靠式审批/提问卡片、实时 `tabular-nums` 回合计时、上下文环明细 Popover，以及 Codex/Claude/Gemini 统一模型目录与双向交互能力。
