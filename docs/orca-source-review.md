# 从 Orca 到 MemCanvas 的协作设计

2026-12-20 · 对照 [stablyai/orca 的 main 快照](https://github.com/stablyai/orca/tree/a7598f09b34db8dd3cad55acf69f08fe23e69cb0)。下面的链接固定在本次阅读的版本。只对照了源码和公开交互，没有安装 Orca 依赖或运行其应用。

**最值得学的是让协调者接收日常进展，让用户只处理必须由人决定的事。** 打开一个项目时，主对话持续承载目标和结论。用户可以深入执行流、文件和证据，回来后仍然知道哪一项在等自己。

## 一次任务应该怎样走

假设你在主对话提出「缩短项目启动等待」。从画布选入上次的启动约束，协调者起草 A 查引擎、B 查 Git、C 在两项结束后复核。确认前显示接收方、资料范围、读写权限和依赖。确认后只启动就绪的 A、B。A 完成时，协调者拿到实测结果。B 请求写入时，用户看到具体路径、原因和当前尝试。点击请求能直接处理，返回后仍能并排查看两项执行流。

复核结束后，在中栏查看变更文件和测试证据。把「Git 状态延后读取」作为候选决策，连同任务、工作树版本和证据写入项目画布。下一次涉及首屏的任务可以直接引用这条决策。以上是验收用的目标流程，下面区分已实现部分和补齐顺序。

## 已接入这一版

| 设计判断 | Orca 源码依据 | 在 MemCanvas 的落点 |
| --- | --- | --- |
| 设置占用整个窗口，退出才回到原位置 | [页面布局和返回入口](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/renderer/src/components/settings/page/settings-page-renderer.tsx#L153-L172)与[搜索和退出处理](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/renderer/src/components/settings/page/use-settings-interaction-controller.ts#L138-L152) | [设置页](../apps/desktop/src/features/settings/SettingsPage.tsx)独立于工作区。原主对话、画布、运行订阅保持挂载，后台页面禁用输入。设置导航只检索标签。账户页单独检索当前返回的身份。 |
| 让用户分清设备、工具、登录身份 | [账户目录](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/renderer/src/components/settings/accounts/account-directory.tsx#L62-L91)与[Codex 系统默认账户](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/renderer/src/components/settings/accounts/codex/accounts-pane-codex-system-default.tsx#L41-L75) | 「本机 Agent」保存项目的默认执行器、路径和漂移检查。「AI 提供商账户」显示当前设备 CLI 返回的登录状态。看不到的用量不按零处理。点击「配置路径」直达对应工具。 |
| 查看账户不启动对话 | [Codex 会话用量查询](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/main/codex/structured/session-lifecycle/codex-session-account-usage.ts#L24-L74)匹配现有连接，缺少连接时短暂启动 App Server | [账户查询](../packages/memcanvas-server/src/memcanvas_server/coding/accounts.py)按需短暂打开 Codex App Server，只请求身份和限额。Claude Code 读取命令行登录摘要。未复用运行中的会话。自定义路径不参与账户探测。 |
| 把使用哪个 Agent 的影响范围说清楚 | [Orca 切换主对话 Agent 的确认](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/renderer/src/components/bots/bot-home-agent-switch-confirm.tsx#L21-L48)和[恢复主对话](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/renderer/src/components/bots/BotHomeChat.tsx#L42-L71) | [输入区](../apps/desktop/src/features/agents/ThreadComposer.tsx)保留已指定 CLI 的会话。旧内置会话展示项目默认 Agent，用户选择或发送时才记录 CLI。已有执行不会因修改偏好而重跑。 |
| 分开起草与派工 | [Orca 协调者工作流](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/cli/skills/guides/orchestration/references/coordinator-loop.md#L3-L20)按依赖找出就绪任务 | MemCanvas 额外保留用户确认。[起草](../packages/memcanvas-server/src/memcanvas_server/orchestration/cli_draft.py)在临时目录使用受限的一次性 CLI。只传选定资料，服务端固定执行器和只读权限。改动授权需重新审阅，生成草案不会启动执行者。 |

[账户页深色](../openspec/changes/agent-first-desktop-workbench/evidence/cli-settings/accounts-dark.png) · [账户页浅色](../openspec/changes/agent-first-desktop-workbench/evidence/cli-settings/accounts-light.png) · [本机 Agent](../openspec/changes/agent-first-desktop-workbench/evidence/cli-settings/local-agents.png)。图中账户和用量来自测试程序。

## 实施优先级

[第 13 批实测](../openspec/changes/agent-first-desktop-workbench/verification.md#协作待处理与中断恢复)已覆盖第 1 项和第 2 项中的派工确认、审批与决策。Git 合入和记忆写回沿用各自的审查流程，尚未推广统一的回执提示。

1. **统一待处理事项。** Orca 的[执行者通知规则](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/shared/orchestration/workers/dispatched-worker-attention.ts#L10-L42)把普通完成交给协调者，把依然需要输入的请求交给用户。[侧栏状态](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/renderer/src/components/bots/bot-sidebar-attention.ts#L14-L40)逐个检查执行者，避免一个失败掩盖另一项仍在工作。MemCanvas 已有任务跳转和分屏审批。左栏计数、中栏事件、右栏待处理现已共用同一条请求记录，按任务、尝试和交互 ID 定位。验收时让 A 完成、B 停在审批、C 等待依赖，用户只收到 B 的一次提醒。在任一处回答，三处同步清除。
2. **中断后先核实结果。** Orca [根据请求标识找回操作](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/cli/orchestration/recovery/orchestration-mutation-recovery.ts#L45-L74)，区分未发送、进行中和结果未知。MemCanvas 已有确认键和版本校验。派工确认已在原任务显示回执核实状态，结果不明时可点「核实结果」。下一步把同样的反馈推广到合入和写回。验收时模拟提交成功但连接断开，重连后只出现一次派工、合入或记忆写入。
3. **让 Git 证据一直跟着任务。** Orca 的[差异标签标识](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/renderer/src/store/slices/editor/git/open-unstaged-diff.ts#L26-L51)含工作树、差异来源、相对路径和执行环境，显示位置可以单独指定。MemCanvas 已有中栏差异和记忆候选。应让每条候选都能沿任务尝试回到当时的基线、文件、测试结果和画布修订。验收时在两个工作树打开同名文件，再让其中一个推进版本。旧证据应明确标为已变化，不能指向最新文件冒充原结果。
4. **再做多账户调度。** Orca [区分系统账户、托管账户和已恢复的会话](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/main/codex/structured/launch/codex-structured-launch-account.ts#L36-L94)，也[分别管理自动选择和运行中切换](https://github.com/stablyai/orca/blob/a7598f09b34db8dd3cad55acf69f08fe23e69cb0/src/renderer/src/components/settings/accounts/account-switching-behavior.tsx#L14-L54)。MemCanvas 当前沿用系统 CLI。后续先实现按设备隔离的账户、显式选择、任务启动时的身份记录，再考虑优先级与暂停。切换默认账户不应静默改变在途任务的身份。额度未知或身份无法确认时留给用户决定。

## 这次保留的边界

- 本机 CLI 可能连接外部模型。查看用量、发送资料起草、授权执行是三个独立动作。账户页不读取凭据文件，不保存令牌，不发模型对话。可选的自动刷新仅在账户页可见且窗口聚焦时运行。
- 桌面主流程移除旧模型服务配置和 Magpie 依赖。引擎保留历史客户端兼容接口，按需初始化，未删除旧配置或密钥。旧分工先改选本机执行器再确认。
- 继续保留项目记忆的人工采纳和版本审查。不自动把完整终端记录或未经核实的模型结论写入长期记忆。
