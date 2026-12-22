## 1. Phase 1：Portal 浮层、Dock 空间治理、统一跨 Agent 模型/力度切换器与原地分支切换

- [x] 1.1 升级 `components/ui/Popover.tsx`（支持 `collisionPadding`、外部锚点与焦点归还）并新增 Base UI `Tooltip.tsx`；迁移全部输入框浮层至 Portal 渲染（绝不遮挡输入正文）；落地统一 `--chat-content-max-width` 对齐轨道、无缝嵌合的 Tucked Tray Stack（`margin-bottom: -8px`）与 `ChatDock` 空间治理（消息流保底 40% 高度 + 纯 CSS `lh`/`cqh` 输入框弹性高度）
- [x] 1.2 重构 `ComposerToolbar.tsx` 与 `ModelEffortSwitcher.tsx`：宽屏去掉多余 `...`（`ResizeObserver` 实测溢出才折叠）、左侧改为纯图标权限按钮（配 Base UI Tooltip）+ 按需模式芯片（`Plan ×`/`Goal ×`）、右侧合并为单一紧凑 `[图标] Model · 力度 ⌄` 触发器；实现顶部全宽跨 Agent 搜索 + 左 Agent Rail + 中去杂音模型列表 + 集成 Codex/Antigravity 思考深度面板（宽屏右列、窄屏底部切换）+ 底部「会话运行设置…」与「管理本机 Agent…」
- [x] 1.3 新增后端安全分支端点 `GET /api/repo/git/branches` 与 `POST /api/repo/git/checkout`（对齐现有 `/api/repo/git/*` 路由，校验本地 `refs/heads` 精确匹配、拒绝活跃直写运行/脏工作区冲突覆盖、发布 `workspace.repo_updated`、同步 OpenAPI/TS），在 22px 框下状态栏落地路径一键复制与原地 Portal 分支切换器，并补齐 Phase 1 单测与 E2E

## 2. Phase 2：Tiptap 纯文本富交互编辑器、行内原子胶囊、持久化草稿与 Skills / 模糊 `@`

- [x] 2.1 引入 `@tiptap/react`、`@tiptap/pm`、`@tiptap/starter-kit`、`@tiptap/extension-placeholder`（合理分包保护 4 大懒加载模块），实现 `PromptEditor.tsx` 纯文本 Schema 编辑器、严格中文 IME 组合态托管与跨刷新/切 Tab 持久化草稿及光标恢复（含 `DraftNotSaved` 降级提示）
- [x] 2.2 实现行内原子 NodeView 胶囊（`@file` 文件图标/点击预览、`memory` 记忆节点/跳转画布、`#image` 编号联动、`$skill` 技能胶囊、`Pasted text` 点击预览且复制还原全文，一次 Backspace 整块删除）与输入期实时 Markdown/代码块装饰层（含语言标签与可点击 `- [ ]` 勾选框）
- [x] 2.3 新增后端只读 `GET /api/canvases/{canvas_id}/skills`（安全扫描项目与用户级 `SKILL.md`，防 symlink 越界与大小上限，同步 OpenAPI/TS）；升级 `/` Portal 菜单为 `命令`（等宽名 + 参数提示 + 描述）+ `技能`（范围标签 + 加载/重试），升级 `@` Portal 菜单为 `记忆节点` / `Bots → 按 → 二级下钻历史会话` / `项目文件`（文件图标 + 文件名/目录分层 + 模糊子序列匹配与字符高亮），并补齐 Phase 2 单测与 E2E

## 3. Phase 3：划词引用、`Replying to` 引用条、整窗格附件/标注、队列拖拽富编辑与拒绝附注审批

- [x] 3.1 实现 `SelectionAddToChatPopover.tsx`（划选对话文本/代码浮出 Portal `[Quote] 加入对话`）与 `ReplyStrip.tsx`（输入框顶部 `Replying to ...` 预览条，点击滚回并高亮原消息、`×` 取消，彻底替换往正文拼 `> xxx` 的粗糙做法）
- [x] 3.2 升级附件闭环：整个聊天窗格支持文件拖拽上传与提示遮罩、图片缩略图带 `#1/#2` 编号角标与上传进度/失败一键重试，以及预览灯箱内轻量画框编号标注器（Annotate，保存标注副本回插草稿）
- [x] 3.3 新增后端 `POST /api/agent/sessions/{session_id}/queue/reorder`（锁内校验 `_sending` 与精确置换）、升级 `Interactions.approval_decision` 透传现有 `ApproveToolRequest.reason`（Claude 原生经 `deny.message` 回传并声明 `decline_feedback: true`，Codex/ACP 严守原生 wire 协议并落盘事件）以及 `AnswerQuestionRequest.attachments` 安全解析（同步 OpenAPI/TS）；升级排队托盘支持拖拽排序、悬停渐变显露编辑/删除、原地多行富编辑（保留附件）与 `⌘/Ctrl` 首条联动高亮；审批卡拒绝时按协议能力提供 1 行纠正说明输入，提问卡支持附带截图回答，并补齐 Phase 3 单测与 E2E

## 4. Phase 4：Orca 级消息流（气泡层次、独立思考行、自然语言工具行、乐观恢复与 Rewind / Fork）

- [x] 4.1 新增后端非破坏性会话端点 `POST /api/agent/sessions/{session_id}/fork` 与 `POST /api/agent/sessions/{session_id}/rewind`（清空 `external_session` 映射并拒绝活跃运行或协调任务回合、对无原生 `resume_session_id` 的后续回合自动注入有界历史上下文、在 `run_repo`/`bot_home`/`timelineRows` 一致过滤 `status='rewound'`，同步 OpenAPI/TS），并在 `coding/output.py` / `output_snapshot()` / `bot_home.py` 持久化并透传 `reasoning_text`、`reasoning_duration_ms`、完整回复与结构化工具元数据
- [x] 4.2 重建消息流与乐观投递体验：右对齐用户圆角气泡（`max-w-[80%]`，悬停显露复制/引用/时间/Rewind）vs 全宽 AI 文档流（悬停显露复制/引用/Fork/滚回顶部/时间，最新回复常驻）；发送立即呈现乐观用户气泡，失败或未登录时在气泡下原地提供 `重试` / `编辑` / `去登录`
- [x] 4.3 新增独立可折叠 `ReasoningRow.tsx`（`🧠 思考中…` / `已思考 4s`，跨视图记忆折叠态）与自然语言工具聚合 `ToolRunRow.tsx`（`读取了 3 个文件 · 运行了 pytest ✓` + 内联已读图片 + 展开结构化工具明细），升级 `InlineTurnDiff`（文件图标/相对路径/语法高亮补丁）与平滑节拍 Markdown（仓库文件路径点击预览/打开），并补齐 Phase 4 单测与 E2E

## 5. Phase 5：全场景双主题目视验收、全量回归、6/6 棘轮与隔离 macOS 打包

- [x] 5.1 实拍 `1440×900` / `1024×680` / `320×680` 明暗双主题全场景截图（空态极简工具栏、Tiptap 行内胶囊与实时 Markdown 代码块、Portal 三列跨 Agent 模型/思考深度切换器不遮正文、`/` Skills 与模糊 `@` 菜单、`Replying to` + 无缝嵌合排队托盘 + 分支切换、`ReasoningRow` + 自然语言 `ToolRunRow` + Diff + 拒绝附注审批），逐屏目视复核并消除所有视觉瑕疵与横向溢出
- [x] 5.2 运行全量 6/6 架构与 UI 棘轮（`--prune` 与 `--require-dist`）、产品/无研究隔离/研究组 pytest、Vitest、全量 Playwright E2E 与 `openspec validate orca-chat-experience-v064 --strict`
- [x] 5.3 在隔离目录 `apps/desktop/src-tauri/target/orca-chat-v064` 完成 macOS `.app`/`.dmg` 打包、深度验签、镜像一致性核验与 6 次侧车冷热启动采样，并归档 `verification.md`
