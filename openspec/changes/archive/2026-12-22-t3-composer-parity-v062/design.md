# MemCanvas v0.62 技术设计：`t3-composer-parity-v062`

## 1. 后端多模态附件管线（C1）

### 1.1 存储与安全边界（零 SQLite Schema 变更）
- 新增模块 `packages/memcanvas-server/src/memcanvas_server/coding/attachments.py`（≤ 250 有效行）：
  - 存储目录：`{workspace_dir}/.memcanvas/attachments/`；
  - 附件 ID 格式：`att_{16 位随机 hex}`，正则严格校验 `^att_[0-9a-f]{16}$`，禁止路径穿越；
  - 元数据以同目录 `{id}.json` 原子写入保存（`id`, `name`, `media_type`, `size_bytes`, `kind`, `stored_name`, `preview_text`, `created_at`）；
  - 体积与类型校验：图片（`image/png`、`image/jpeg`、`image/webp`、`image/gif`）≤ 10 MiB；文本/代码/日志/JSON/Markdown/PDF/通用文件 ≤ 25 MiB；拒绝 0 字节文件；
  - `resolve_composer_attachments(ws_dir, refs)` 校验全部引用均归属于当前工作区 `.memcanvas/attachments/` 且文件存在。

### 1.2 REST 端点与契约
- 新增路由 `packages/memcanvas-server/src/memcanvas_server/routers/attachments.py`（由 `routers/sessions.py` 挂载）：
  - `POST /api/canvases/{canvas_id}/composer-attachments`：支持 `multipart/form-data`（`file: UploadFile`），写入并返回 `ComposerAttachment`（含 `url` 与文本预览片段）；
  - `GET /api/canvases/{canvas_id}/composer-attachments/{attachment_id}`：返回 `FileResponse` 与正确 `Content-Type`（用于前端缩略图/预览）；
  - `DELETE /api/canvases/{canvas_id}/composer-attachments/{attachment_id}`：删除未发送附件文件与元数据。
- 在 `schemas.py` 与 `runtime/turn_queue.py` 中：
  - 新增 `ComposerAttachment` 与 `ComposerAttachmentRef`；
  - `CodingRunRequest` 与 `QueueOptions` 新增 `attachments: list[ComposerAttachmentRef] = Field(default_factory=list)`（默认空列表，完全向后兼容）；
  - `launch.py` 解析附件并存入 `run.config["attachments"]`，通过 `build_coding_task_packet` 附加 `## Attached Files & Context` 段落（文件路径、类型、大小与小文本内联节选）。

### 1.3 跨 CLI 透传协议
- **Codex App Server**（`coding/codex_app_server.py`）：`turn/start` 的 `input` 组装为 `[{"type": "text", "text": prompt}, *[{"type": "localImage", "path": str(att.path)} ...]]`；Codex `exec` 回退通道通过 `-i <path>` 透传图片附件。
- **Claude Code 双向 `stream-json`**（`coding/dialects/claude_session.py`）：有图片附件时 `message.content` 发送 Anthropic 多模态块数组 `[{"type": "text", "text": prompt}, {"type": "image", "source": {"type": "base64", "media_type": ..., "data": ...}}]`；无图片附件时保持原 `str` 格式零破坏。
- **Gemini ACP**（`coding/dialects/acp.py`）：`session/prompt` 的 `prompt` 列表附带标准 ACP `{"type": "image", "mimeType": ..., "data": ...}` 块。

## 2. 前端输入框架构与 5 项减法（C2 + C3）

### 2.1 5 项减法落地
1. **`ChatReferences` 去抖动**：仅当会话存在显式记忆节点引用（结构化胶囊或遗留 `@HEAD:` 标记）时展示，普通打字零弹出；`/plan` 直接承接当前草稿启动内联分工起草。
2. **`ContextUsagePopover` 按需显现**：`known === false` 时返回 `null`，新会话不占工具栏槽位；高水位（`percent >= 70`）附加轻微提醒色。
3. **移除 `.mc-status` 多余行**：删除 `ComposerCard.tsx` 底部长出的独立补充指令条，将 `⌘/Ctrl ↵` 提示融合进运行中 placeholder 与主按钮 `title`。
4. **跨 CLI 一级统一模型搜索**：`AgentModelPopover.tsx` 拉取全量可用 CLI 目录并按 Agent 分组渲染，搜索框单步匹配所有可用模型并在点击时同步切换 `executor + model + default_effort`；刷新改为右上角图标按钮；高级选项内保留自定义模型 ID、执行器手动覆盖（兼容无模型列表的 Custom CLI）、传输协议与恢复自动。
5. **统一附件与托盘视觉**：收束 `ComposerDock`、`DockedPromptCard`、`ComposerTrayStack` 的间距与边线层级，避免 4 层重叠边框。

### 2.2 拆分胶囊、24px 环境条与键盘流
- **`EffortPopover.tsx`**：独立推理力度轻胶囊（仅当前选中模型存在可用 `efforts` 时展示），一键切换 `low / medium / high / xhigh / max` 并即时保存。
- **`ComposerEnvBar.tsx`**：紧贴 `.chat-box` 下方的 24px 极轻无边框环境条（仅 Git 仓库可见），左侧展示当前分支名（可点击跳 Git 视图）及脏文件计数，右侧一键切换 `本机工作区 (direct)` ↔ `隔离工作树 (worktree)`。
- **`usePromptHistory.ts`**：按会话缓存已发送指令历史，空输入框或光标位于位置 0 时按 `↑/↓` 切换历史指令并保留未发送草稿。
- **快捷键**：`Shift+Tab` 循环权限模式；`⌘/Ctrl+Shift+M` 开模型菜单、`⌘/Ctrl+Shift+E` 开力度菜单、`⌘/Ctrl+Shift+A` 开权限菜单；斜杠命令新增 `/clear`、`/diff`、`/new`，且斜杠输入永不触发运行中 `steer`。

### 2.3 原生 `<textarea>` + 统一胶囊栏与多模态上传（零依赖膨胀）
- **编辑内核决策**：保留原生 `<textarea>` 确保 macOS WKWebView 原生 CJK IME、选区、撤回栈及 0 KB 第三方富文本体积增量；在 `.chat-box` 顶部内嵌统一的 **`ComposerPillBar.tsx`**，同时承载：
  1. **图片缩略图卡片**（剪贴板 `Cmd+V` 贴图 / 拖拽 / `+` 选本地文件上传，支持点击灯箱预览与 `×` 删除并同步清理服务端）；
  2. **本地文件/文件夹卡片**（显示文件名与体积，拖拽整个卡片区域出现清晰 Drop 蒙层提示）；
  3. **大文本粘贴自动折叠卡片**（`onPaste` 文本 > 16 KiB 时自动上传为 `.txt` 文本片段附件并展示「粘贴片段 · N 行 · X KB」，支持点击预览与 `×` 删除；按住 `⌘/Ctrl+Shift+V` 或显式原生粘贴可原样直贴）；
  4. **画布记忆节点胶囊**（`memoryRefsBySession` 结构化存储：通过 `@` 补全或画布「引用到对话」添加后直接显示「决策 · 标题 ×」胶囊并支持点击回跳节点或一键「带引用起草分工」，不再向 `<textarea>` 倾倒 `@[标题](canvas@HEAD:id)` 裸语法，发送时自动拼装为相同协议格式保持后端 100% 兼容）；
  5. **Diff 行批注胶囊**（统一并入 `ComposerPillBar`）。

## 3. 架构棘轮与兼容保障
- 严守 6/6 架构与 UI 棘轮：零新增 `.css` 文件（样式复用 `app.css` Token 与 `composer.css`）、零新增硬编码 `#hex`（保持 `ui-design.baseline` 为 0）、新文件均低于 350/400 行上限、`OpenAPI` 与 `schema.generated.ts` 零漂移、4 大重包保持懒加载。
