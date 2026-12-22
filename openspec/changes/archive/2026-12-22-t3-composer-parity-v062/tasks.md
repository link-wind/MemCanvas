## 1. C1：后端多模态附件上传、队列透传与跨 CLI 协议适配

- [x] 1.1 新增 `packages/memcanvas-server/src/memcanvas_server/coding/attachments.py` 与 `routers/attachments.py`，实现工作区隔离的 `POST/GET/DELETE /api/canvases/{canvas_id}/composer-attachments`（图片 ≤ 10 MiB、文件 ≤ 25 MiB、安全 ID 与路径校验）
- [x] 1.2 在 `schemas.py`、`runtime/turn_queue.py`、`runtime/launch.py`、`runtime/execution.py`、`coding/packet.py`、`coding/runner.py` 接入 `attachments` 透传，分别适配 Codex App Server `localImage`（及 `exec -i`）、Claude `stream-json` base64 `image` 块与 Gemini ACP `image` 块，并同步 OpenAPI 与 TypeScript 生成契约
- [x] 1.3 新增离线后端单测 `tests/test_composer_attachments.py`，覆盖上传校验、路径越界拒绝、图片/文本跨 Codex/Claude/ACP 透传、排队回合携带附件与删除清理

## 2. C2：5 项输入框减法、拆分模型/力度胶囊、环境条与 T3 键盘工作流

- [x] 2.1 落地 5 项减法：移除普通打字自动跳出的 `ChatReferences` 条（`/plan` 承接当前草稿）、无用量时隐藏 `ContextUsagePopover` 空圆环、删除运行中 `.mc-status` 额外行、收束统一顶部托盘视觉、重构 `AgentModelPopover.tsx` 为跨 CLI 一级分组统一搜索
- [x] 2.2 新增独立推理力度胶囊 `EffortPopover.tsx` 与 Git 24px 极轻环境条 `ComposerEnvBar.tsx`（分支展示 + 一键切换 `本机工作区 / 隔离工作树`）
- [x] 2.3 新增 `usePromptHistory.ts`（空框 `↑/↓` 历史回溯与草稿恢复）、`Shift+Tab` 权限循环、`⌘/Ctrl+Shift+M/E/A` 快捷键及 `/clear`、`/diff`、`/new` 斜杠命令（且斜杠输入不误触发 Steer）

## 3. C3：统一胶囊栏、记忆节点去裸语法、大粘贴自动折叠与截图/文件拖拽上传

- [x] 3.1 新增 `ComposerPillBar.tsx` 与附件状态管理（`attachmentsBySession` / `memoryRefsBySession`），支持剪贴板 `Cmd+V` 贴截图、拖拽图片/文件进入输入框（含 Drop 提示）、`+` 菜单选本地文件上传、图片缩略图预览与一键删除
- [x] 3.2 落地 >16 KiB 大段文本粘贴自动折叠为可预览文本附件卡片（支持 `⌘/Ctrl+Shift+V` 原样直贴）；`@` 记忆节点引用与画布「引用到对话」转为干净胶囊（不泄露 `@HEAD:id` 裸语法，发送时自动无损序列化）；Diff 行批注统一收纳进 `ComposerPillBar`
- [x] 3.3 补齐前端单测与全栈 E2E（覆盖 5 项减法、拆分模型/力度、统一跨 CLI 搜索、环境条切换、历史回溯与快捷键、贴图/拖拽上传、大粘贴折叠与离线 Codex 真实收到 `localImage`），同步适配既有测试选择器

## 4. 验收：双主题实景截图审查、全量回归与隔离 macOS 打包

- [x] 4.1 实拍 1440×900 / 1024×680 明暗双主题（空态清爽输入框、拆分模型/力度与统一搜索浮层、图片/文本/记忆节点胶囊栏与环境条、运行中精简状态），逐屏目视复核对齐、对比度与 0 px 溢出
- [x] 4.2 运行全量 6/6 架构与 UI 棘轮（`--prune` 与 `--require-dist`）、产品/干净/研究组 pytest、Vitest、全量 Playwright E2E 与 `openspec validate t3-composer-parity-v062 --strict`，在隔离目录 `apps/desktop/src-tauri/target/t3-composer-v062` 完成 macOS 打包、验签、冷热启动采样并归档 `verification.md`
