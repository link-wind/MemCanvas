## MODIFIED Requirements

### Requirement: 宿主机 MCP 注册表与项目作用域 `memcanvas-mcp` 默认自动投递

本地服务 SHALL 维护宿主机统一 MCP 服务配置（默认内置并自动启用指向当前活跃工作区/项目的 `memcanvas` MCP 服务，同时支持用户在设置页以卡片化表单新增、编辑、启停和删除自定义本地 stdio 或远程 HTTP MCP 服务）。配置持久化与 REST/OpenAPI 契约 MUST 严格保护凭据安全：所有环境变量密钥与鉴权请求头在读取响应、运行事件与日志中均以脱敏占位展示，绝不明文回传或泄漏至子进程无关参数。

项目作用域 `memcanvas-mcp` 的 `slim` 与 `full` profile 均 MUST 暴露只读工具 `memcanvas_thread_read`，使任意受宿主机 MCP 投递的编码 CLI 在接收跨 CLI 上下文交接后可直接按条目 ID 分页回读被省略的历史回合与工具输出，而不增加多余写权限工具面。

#### Scenario: 用户无需手工配置即可在任意受支持 CLI 中直接调用项目记忆 MCP 工具

- **WHEN** 用户打开一个已绑定的项目工作区并在桌面端直接使用 Codex、Claude Code、Antigravity 或 Gemini 发起会话（包括跨 CLI 上下文交接后的回合）
- **THEN** 系统自动构造当前项目作用域的 `memcanvas` MCP 定义并随会话注入，CLI 可直接调用 `memcanvas_compile` / `memcanvas_sync_drift` / `memcanvas_overview` 读写同一项目记忆，并可通过 `memcanvas_thread_read` 分页回读被省略的历史上下文条目

#### Scenario: 用户在设置页添加自定义 MCP 服务且凭据不泄漏

- **WHEN** 用户在设置页「MCP 服务」分组中新增一个带敏感环境变量的本地 stdio MCP 服务并刷新页面
- **THEN** 设置页仅显示密钥已设置状态与非敏感元数据，不向前端或日志回传环境变量明文
