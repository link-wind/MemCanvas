# MemCanvas v0.62 提案：对齐 T3 Code 级对话输入框（5 项减法 + 控件精修 + 多模态附件闭环）

## 1. 背景与痛点

完成 v0.61 的前端地基、可拖动三栏壳层与 7 项主界面减法后，底部对话输入框仍与 **T3 Code（`pingdotgg/t3code`）** 的产品化对话体验存在两类差距：

1. **视觉与交互噪声（5 项待减法）**：
   - 普通打字时，`ChatReferences` 立即在输入框上方弹出「用这段话起草分工」条，造成页面跳动；
   - 新会话无 token 数据时，右下角常驻无信息的空上下文圆环；
   - 运行中且支持 Steer 时，卡片底部额外撑出一行 `.mc-status`「补充指令 ⌘/Ctrl ↵」，与主按钮 `⌘/Ctrl` 态和排队托盘「立即插话」重复；
   - `AgentModelPopover` 采用「先切执行器再选模型」的两步嵌套，且将模型名与推理力度揉成一个长按钮；
   - 输入框上方可同时叠出最多 4 层离散条带（引用条、工作者 Dock、停靠审批卡、排队托盘）。
2. **核心输入能力代差（P0 + P1）**：
   - 模型与推理力度未拆分，改力度需要打开大弹窗；
   - 缺少 T3 Code 风格的 24px 轻量 Git 环境条（当前分支 + `Local / Worktree` 一眼可见可切）；
   - 缺少键盘驱动工作流（空框 `↑/↓` 历史回溯、`Shift+Tab` 循环权限、`⌘/Ctrl+Shift+M/E/A` 快捷键、`/clear` / `/diff` / `/new` 斜杠命令）；
   - 引用画布节点在输入框中暴露丑陋的 `@[标题](canvas@HEAD:id)` 裸语法，且粘贴大段日志（>16 KiB）直接撑爆输入框；
   - 缺少真实的多模态附件闭环（剪贴板 `Cmd+V` 贴截图、拖拽图片/代码/日志文件上传，以及后端透传给 Codex App Server / Claude `stream-json` / Gemini ACP）。

## 2. 本期目标（v0.62）

在零破坏后端 SQLite Schema 与零放松 6 道架构/UI 棘轮（0 新增私有 `.css`、0 新增硬编码 `#hex`、4 大重包懒加载、OpenAPI 零漂移）的前提下，一次性落地：

1. **C1 — 后端多模态附件管线与跨 CLI 透传**：新增工作区隔离的临时附件上传/读取/删除 REST 接口与 `CodingRunRequest.attachments` / `QueuedTurnItem.attachments` 契约，支持图片（≤10 MiB）与文本/代码/PDF 文件（≤25 MiB），分别映射至 Codex App Server `localImage`（及 `exec -i`）、Claude `stream-json` base64 `image` 块、Gemini ACP `image` 块与结构化文件上下文，并同步 OpenAPI / TypeScript 契约。
2. **C2 — 5 项输入框减法、拆分模型/力度胶囊、环境条与 T3 键盘工作流**：移除普通打字自动跳出条、隐藏无数据空圆环、移除运行中多余 `.mc-status` 行、收束统一顶部托盘视觉、合并跨 CLI 统一分组模型搜索、拆出独立 `EffortPopover` 轻胶囊、新增 24px Git 分支与 `Local ↔ Worktree` 环境条、落地 `↑/↓` 历史回溯与 `Shift+Tab` / `⌘⇧M/E/A` 快捷键及 `/clear` / `/diff` / `/new` 命令。
3. **C3 — 原子化引用胶囊、大粘贴自动折叠与截图/文件拖拽上传 UI**：保持原生 `<textarea>` 的零依赖、原生 CJK IME 与零 bundle 膨胀优势，在其内部顶部打造统一的 T3 风格附件与引用胶囊栏（图片缩略图预览/删除、文件卡片、粘贴 >16 KiB 自动折叠为文本片段卡片且支持 `⌘⇧V` 原样直贴、画布节点 `@` 引用直接转为干净胶囊不再向文本泄露 `@HEAD:id`、Diff 行批注统一收纳），支持剪贴板贴图、拖拽文件高亮上传及 `+` 菜单上传本地文件。
4. **验收**：双主题 1440×900 / 1024×680 / 320×680 实拍截图目视复核、全量 6/6 棘轮、后端/干净/研究组 pytest、Vitest、全量 Playwright E2E 与隔离目录 `apps/desktop/src-tauri/target/t3-composer-v062` macOS 打包验签。
