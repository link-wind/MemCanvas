import { ChevronRight } from "lucide-react";

import type { CodingAgentId } from "../../api/types";
import { Badge, Button, cn, Input, SegmentedControl, SelectMenu } from "../../components/ui";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

const agentNames: Record<CodingAgentId, string> = {
  claude: "Claude Code",
  codex: "Codex",
  agy: "Antigravity",
  dsh: "DSH",
  custom: "Custom",
};
const agentIds = Object.keys(agentNames) as CodingAgentId[];

export function CodeModeControls() {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const agents = useWorkspaceStore((s) => s.codingAgents);
  const discovering = useWorkspaceStore((s) => s.discoveringCodingAgents);
  const refreshCodingAgents = useWorkspaceStore((s) => s.refreshCodingAgents);
  const selectedAgent = useInspectorStore((s) => s.selectedCodingAgent);
  const execution = useInspectorStore((s) => s.codingExecutionMode);
  const transport = useInspectorStore((s) => s.codingTransport);
  const permission = useInspectorStore((s) => s.permissionMode);
  const baseRef = useInspectorStore((s) => s.codingBaseRef);
  const model = useInspectorStore((s) => s.codingModel);
  const allowDangerousAuto = useInspectorStore((s) => s.allowDangerousAuto);
  const setAgent = useInspectorStore((s) => s.setSelectedCodingAgent);
  const setExecution = useInspectorStore((s) => s.setCodingExecutionMode);
  const setTransport = useInspectorStore((s) => s.setCodingTransport);
  const setPermission = useInspectorStore((s) => s.setPermissionMode);
  const setBaseRef = useInspectorStore((s) => s.setCodingBaseRef);
  const setModel = useInspectorStore((s) => s.setCodingModel);
  const setAllowDangerousAuto = useInspectorStore((s) => s.setAllowDangerousAuto);

  const selected = agents.find((agent) => agent.id === selectedAgent);
  const options = agentIds.map((id) => {
    const agent = agents.find((entry) => entry.id === id);
    const available = agent?.available ?? false;
    const status = available ? (zh ? "可用" : "Available") : (zh ? "不可用" : "Unavailable");
    return {
      value: id,
      label: agent?.name ?? agentNames[id],
      description: status,
      disabled: !available,
      icon: <span aria-hidden="true" className={cn("block size-1.5 rounded-full", available ? "bg-success-ink" : "bg-ink-faint")} />,
      trailing: agent?.version && (
        <Badge className="max-w-28 font-mono">
          <span className="truncate" title={agent.version}>{agent.version}</span>
        </Badge>
      ),
    };
  });

  return (
    <section aria-label={zh ? "编码设置" : "Coding settings"} className="space-y-2 border-b border-border-subtle pb-3">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="text-xs font-medium text-ink-secondary">{zh ? "编码 Agent" : "Code Agent"}</span>
        <SelectMenu
          ariaLabel={zh ? "编码 Agent" : "Code Agent"}
          value={selectedAgent}
          options={options}
          onSelect={setAgent}
          variant="subtle"
          size="xs"
          className="max-w-full"
          menuClassName="w-64"
        />
        {selected?.available && selected.version && (
          <Badge className="max-w-full font-mono">
            <span className="truncate" title={selected.version}>{selected.version}</span>
          </Badge>
        )}
      </div>
      {!agents.some((agent) => agent.available) && (
        <div className="flex flex-wrap items-center gap-1 text-xs text-ink-secondary">
          {discovering ? (
            <span role="status">{zh ? "正在检测本机编码 CLI…" : "Checking for local coding CLIs…"}</span>
          ) : (
            <>
              <span>{zh ? "未检测到可用的编码 CLI。" : "No coding CLI is available."}</span>
              <Button size="sm" variant="ghost" onClick={() => void refreshCodingAgents()}>
                {zh ? "重新检测" : "Check again"}
              </Button>
            </>
          )}
        </div>
      )}
      <SegmentedControl
        ariaLabel={zh ? "执行方式" : "Execution mode"}
        value={execution}
        onChange={setExecution}
        size="xs"
        fullWidth
        options={[
          { value: "direct", label: zh ? "当前分支直写" : "Direct" },
          { value: "worktree", label: zh ? "Worktree 隔离" : "Worktree" },
        ]}
      />
      <SegmentedControl
        ariaLabel={zh ? "权限模式" : "Safety mode"}
        value={permission}
        onChange={setPermission}
        size="xs"
        fullWidth
        options={[
          { value: "read-only", label: zh ? "只读" : "Read-only" },
          { value: "ask", label: zh ? "审批" : "Ask" },
          { value: "auto", label: zh ? "自动" : "Auto" },
        ]}
      />
      <details className="mc-disclosure">
        <summary className="flex w-fit items-center gap-1 rounded-sm py-1 text-xs font-medium text-ink-secondary hover:text-ink-primary">
          <ChevronRight size={13} className="mc-chevron" aria-hidden="true" />
          {zh ? "高级选项" : "Advanced options"}
        </summary>
        <div className="space-y-2 pt-1 text-xs text-ink-secondary">
          {execution === "worktree" && (
            <label className="block space-y-1">
              <span>{zh ? "基础引用（可选）" : "Base ref (optional)"}</span>
              <Input value={baseRef} onChange={(e) => setBaseRef(e.target.value)} placeholder="HEAD" className="h-8 font-mono text-xs" />
            </label>
          )}
          {selected?.supports_acp && (
            <div className="space-y-1">
              <span>{zh ? "通信协议" : "Transport"}</span>
              <SegmentedControl
                ariaLabel={zh ? "通信协议" : "Transport"}
                value={transport === "acp" ? "acp" : "stream-json"}
                onChange={(next) => setTransport(next)}
                size="xs"
                fullWidth
                options={[
                  { value: "stream-json", label: "stream-json" },
                  { value: "acp", label: "ACP (JSON-RPC)" },
                ]}
              />
            </div>
          )}
          <label className="block space-y-1">
            <span>{zh ? "模型（可选）" : "Model (optional)"}</span>
            <Input value={model} onChange={(e) => setModel(e.target.value)} className="h-8 font-mono text-xs" />
          </label>
          {permission === "auto" && (
            <label className="flex items-start gap-2 rounded-sm bg-warning-bg px-2 py-1.5 text-warning-ink">
              <input
                type="checkbox"
                checked={allowDangerousAuto}
                onChange={(e) => setAllowDangerousAuto(e.target.checked)}
                className="mt-0.5 shrink-0 accent-accent-primary"
              />
              {zh ? "本次运行允许 CLI 跳过权限检查" : "Allow the CLI to bypass permission checks for this run"}
            </label>
          )}
        </div>
      </details>
    </section>
  );
}
