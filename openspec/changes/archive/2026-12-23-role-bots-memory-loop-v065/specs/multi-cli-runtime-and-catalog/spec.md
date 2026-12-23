## ADDED Requirements

### Requirement: 会话启动链路原生承接宿主机 MCP 投递与 Bot 职责上下文

`launch` 与各编码 CLI 方言启动链路（Codex App Server / `exec`、Claude Code 双向与单向 `stream-json`、Antigravity ACP、Gemini ACP）SHALL 在发起回合前统一解析两类上下文：
1. 若会话归属于某个带有 `SOUL`、安全边界或默认 Skills 的岗位化 Bot，系统 MUST 将其稳定编入任务包提示词段，同时保持项目记忆共享与只读/工作树安全校验不受削弱；
2. 针对非隔离探针的正常编码会话，系统 MUST 计算经 `ownNames` 过滤后的宿主机 MCP 投递清单，通过对应方言原生协议注入，并将实际投递的宿主机 MCP 名称集合持久化或记录于会话运行态（探针与只读零对话目录探测仍 MUST 严格禁用所有项目与宿主机 MCP 插件，确保零副作用）。

#### Scenario: 正常编码会话获得宿主机 MCP 与 Bot SOUL，零对话目录探针保持绝对纯净

- **WHEN** 用户在「缺陷排查专家」Bot 下启动一次 Codex App Server 或 Antigravity ACP 回合，同时后台触发一次目录探活
- **THEN** 编码会话同时注入该 Bot 的 `SOUL`/默认 Skills 与经 `ownNames` 过滤后的宿主机 MCP（含项目作用域 `memcanvas`），而目录探活依然在隔离空目录与禁用 MCP 状态下运行
