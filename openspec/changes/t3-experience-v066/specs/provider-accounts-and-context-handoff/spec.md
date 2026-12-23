## Purpose

定义 MemCanvas 的多账号提供商实例隔离与热切机制、跨 CLI 确定性零 LLM 上下文交接引擎，以及供交接后目标 CLI 按需分页回读省略历史的 `memcanvas_thread_read` 契约，彻底消除多账号串号与 `A → B → A` 跨驱动对话失忆。

## ADDED Requirements

### Requirement: 多账号提供商实例隔离、配额探测与热切

本地服务 SHALL 支持为每个已注册本机编码 CLI（Codex、Antigravity、Claude Code 等）管理多个命名账号实例（以稳定 `provider_instance_id` 标识；默认系统实例 ID 等于驱动 ID，以保障既有会话与偏好的零迁移向后兼容）。系统 MUST 为非默认账号实例提供严格隔离的凭据与运行环境，严禁跨账号覆盖凭据或在 macOS 上覆写 `HOME`：

- **Codex**：基于 Shadow `CODEX_HOME` 运行——将共享的 `sessions`、`sqlite`、`skills`、`worktrees`、`logs` 与共享 `CODEX_SQLITE_HOME` 关联至统一会话库，同时将 `auth.json`、`models_cache*.json` 严格隔离于各实例私有目录；同一驱动下的不同 Codex 实例共享 `continuation_key`，允许用户在对话中途热切账号并继续通过原生 `thread/resume` 无缝续接同一会话。
- **Antigravity (`agy`)**：为每个非默认实例创建经 SHA-256 派生路径、权限 `0o700` 的独立数据目录，并通过 `--gemini-dir`、`--app-data-dir antigravity-acp`、`AGY_ACP_FORCE_FILE_STORAGE=1`、`AGY_CLI_FORCE_FILE_TOKEN_STORAGE=1` 与 `SSH_CONNECTION=127.0.0.1 0 127.0.0.1 0` 强制文件凭据隔离并阻止后台探针自动弹浏览器；发起交互式登录时通过安全 `BROWSER` 钩子捕获 OAuth 链接交给宿主机浏览器，并通过 `agy usage` 探测配额。
- **Claude Code**：为每个非默认实例配置独立 `CLAUDE_CONFIG_DIR`（在 macOS 上严禁覆写 `HOME`），并剥离嵌套 CLI 会话环境变量。

设置页「账户与模型」视图与底部对话框切换器 SHALL 支持新增、重命名、登录、刷新配额/模型目录、删除非默认实例以及一键切换会话所使用的提供商实例，并在所有响应与日志中严格脱敏凭据信息。

#### Scenario: 同一对话中途从 Codex 账号 A 热切到 Codex 账号 B 并原生续接

- **WHEN** 用户在 Codex 账号 A 触发额度上限后，在底部切换器中选择已登录的 Codex 账号 B 并继续发送消息
- **THEN** 服务端使用账号 B 的 Shadow `CODEX_HOME`（持有账号 B 私有 `auth.json` 并共享 `sessions`/`sqlite` 与 `continuation_key`）发起原生 `thread/resume`，完整保留既有上下文且不污染账号 A 凭据

#### Scenario: 配置多个 Antigravity 与 Claude 账号彼此完全隔离且不弹出后台浏览器

- **WHEN** 用户新建 Antigravity 实例 2 与 Claude 实例 2 并分别完成登录和配额刷新
- **THEN** Antigravity 实例 2 读写自身 `0o700` 独立目录并上报真实配额、后台探针不抢弹浏览器；Claude 实例 2 仅使用各自 `CLAUDE_CONFIG_DIR` 且不改动 `HOME`

### Requirement: 确定性零 LLM 跨 CLI 上下文交接与 `A → B → A` 防失忆

当会话在相同或不同驱动之间流转时，系统 MUST 精确追踪每个原生外部会话句柄（`external_session`）最后同步的运行标识与行号（`last_seen_run_id`、`last_seen_rowid`）及压缩失效标记（`retired_by_compaction`），并向后兼容旧版纯字符串格式。当目标驱动不是最近一次有效回合的执行驱动（如 `A → B → A`）、存在跨驱动中间回合或原原生会话因上下文溢出/压缩失效时，系统 MUST 禁止静默复用过期的原生续接句柄，而应启动新原生线程并执行确定性零 LLM 上下文交接。

确定性上下文交接引擎 SHALL 计算动态交接预算（上限 `16,000` tokens / `64 KiB`，按本轮附带图片每张 `8,192`、文件每份 `4,096` 扣减预算），并严格按 7 级优先级打包对话与工具成果：
1. 最新用户指令；
2. 最新助手回复；
3. 首条用户指令（锚定原始任务目标）；
4. 最新命令与文件操作结果（命令输出保留末尾 `2 KiB` 尾部截断以保住真实报错）；
5. 最新 `file_change` 变更文件路径集合；
6. 其余历史回合（由新到旧）；
7. 其余历史工具事件。

打包器 MUST 对面向 `agy` 的内容执行 `/\u2060` 斜杠转义以防历史命令误触发 ACP 斜杠解析，并将所有被省略的历史条目 ID 按时间顺序附在交接摘要中。交接投递 MUST 采用两阶段状态机（`pending → injected | inline`）：对支持原生前置注入的驱动（如 Codex `thread/inject_items`）优先原生注入，若驱动返回 `-32601` 或不支持则确定性降级为内联交接块（Claude 记录 `inline_context_length`）。若上一轮因失败/中断未能成功消费用户附件，系统 SHALL 在下一轮自动结转该附件；若原生线程触发上下文溢出错误，系统 SHALL 标记原句柄失效并在新原生线程上自动执行一次确定性交接重试。

#### Scenario: `A → B → A` 跨 CLI 切换后完整携带中间回合而不失忆

- **WHEN** 用户在 Codex 完成第 1 轮，切到 Claude 完成第 2 轮，再切回 Codex 发起第 3 轮
- **THEN** 服务端检测到第 1 轮的 Codex 外部会话落后于第 2 轮（`last_seen_rowid` 不匹配），拒绝复用旧 Codex 线程，转而启动新 Codex 线程并通过确定性交接投递第 1–2 轮关键上下文及省略项 ID 索引

#### Scenario: 切换至外源 CLI 前展示待交接预告且不打断当前活跃会话

- **WHEN** 用户在已有对话的会话中将目标模型切换为另一驱动（如 Codex → Antigravity）但尚未发送下一条消息
- **THEN** 对话流底部呈现待交接预告卡（`<HandoffRow pending />`）且不销毁当前外部会话；仅在用户真正发送下一条消息时提交交接并落盘为系统交接分割线

#### Scenario: 同 CLI 仅切换模型或推理力度与 `/clear` 武装清空

- **WHEN** 用户在同一驱动内仅调整模型或推理力度，或在输入框触发 `/clear`
- **THEN** 同驱动微调仅渲染轻量切换说明而不触发跨 CLI 交接；触发 `/clear` 后展示武装横幅，确认或发送新消息后开启全新原生上下文并在对话流中记录分割标记

### Requirement: 供交接后目标 CLI 按需回读省略项的 `memcanvas_thread_read`

`memcanvas-mcp` SHALL 提供只读工具 `memcanvas_thread_read(session_id, item_id, text_offset=0, max_chars=...)`，允许已接收跨 CLI 上下文交接的任意 CLI 按条目 ID 回读被省略的历史消息、思考内容或工具输出。服务端 MUST 校验工作区会话访问边界、过滤已回滚（`status='rewound'`）记录、将单次返回上限钳制在 `30 KiB` 以内，并采用 UTF-16 代理对安全切片（绝不在多字节字符或代理对中间截断）返回 `text` 与 `next_text_offset`（读完为 `null`）。

#### Scenario: 目标 CLI 分页回读被省略的长历史输出

- **WHEN** 交接后的目标 CLI 根据交接摘要中的 `omitted_item_ids` 调用 `memcanvas_thread_read(session_id, item_id, text_offset=0)` 读取一条 `50 KiB` 的历史命令日志
- **THEN** 工具在单次 `30 KiB` 限制内返回首段安全切片与非空 `next_text_offset`，随后按该偏移读取剩余内容直至 `next_text_offset` 为 `null`
