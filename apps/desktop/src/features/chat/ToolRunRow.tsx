import { useContext } from "react";
import { FindActive, revealOnMatch } from "./useThreadFind";
import { elapsedRef, pauseOffscreen } from "./domTimer";
import { ChevronRight, FilePenLine, FileText, Globe, Search, Terminal, Wrench } from "lucide-react";
import type { AgentTraceToolCall } from "../../api/types";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useChatDisclosure } from "./useChatDisclosure";
import { imagePath, RepoImage, RepoLink } from "./RepoLink";
import { describeTool, toolSummary, type ToolInfo } from "./toolSummary";

const icons = { read: FileText, edit: FilePenLine, command: Terminal, search: Search, web: Globe, other: Wrench };

function ToolLine({ tool, id, zh }: { tool: ToolInfo; id: string; zh: boolean }) {
  const finding = useContext(FindActive);
  const [open, toggle] = useChatDisclosure("tool-output", id);
  const Icon = icons[tool.kind];
  return <div>
    <div className="mc-tool-line">
      <Icon size={14} />
      <div title={tool.name}>
        {tool.command && <code>{tool.command}</code>}
        {tool.paths.map((path, i) => <div key={i}><RepoLink value={path} /></div>)}
        {!tool.command && !tool.paths.length && tool.name}
      </div>
      <span className={tool.failed ? "text-warning-ink" : undefined}>
        {tool.running ? "…" : (tool.failed ? "✗ " : "✓ ") + tool.ms + " ms"}
      </span>
      {tool.output && <button type="button" aria-label={(zh ? "工具输出 " : "Output ") + tool.name}
        aria-expanded={open} onClick={() => toggle(!open)}><ChevronRight size={14} /></button>}
    </div>
    {(open || finding) && <pre hidden={!open} data-find-fold ref={revealOnMatch(() => toggle(true))} className="my-1 max-h-48 overflow-auto whitespace-pre-wrap rounded-md bg-surface-subtle p-2">{tool.output}</pre>}
  </div>;
}

export function ToolRunRow({ runId, calls, zh, elapsed, status, started }: {
  runId: string; calls: AgentTraceToolCall[]; zh: boolean; elapsed: number | null; started?: number; status: string;
}) {
  const finding = useContext(FindActive);
  const [open, toggle] = useChatDisclosure("tools", runId);
  const root = useWorkspaceStore(s => s.workspace?.repo_root);
  const tools = calls.map(call => describeTool(call, root));
  const summary = toolSummary(tools, zh);
  return <div className="mc-tool-run">
    <button type="button" className="chat-line mc-working-status" data-status={status}
      aria-expanded={open} onClick={() => toggle(!open)} title={summary}>
      <Wrench size={14} ref={started != null ? pauseOffscreen : undefined} className={started != null ? "motion-safe:animate-pulse" : undefined} />
      <span>{["cancelled", "interrupted"].includes(status) ? zh ? "已停止 · " : "Stopped · "
        : status === "failed" ? zh ? "失败 · " : "Failed · " : ""}{summary}</span>
      {started != null ? <small className="mc-elapsed"> · <span ref={elapsedRef(started)} /></small> : elapsed != null && <small className="mc-elapsed"> · {elapsed}s</small>}
      <ChevronRight size={13} />
    </button>
    {(open || finding) && <div hidden={!open} data-find-fold ref={revealOnMatch(() => toggle(true))} className="chat-detail">{tools.map((tool, i) => {
      const id = runId + ":" + (calls[i].call_id || i);
      return <ToolLine key={id} id={id} tool={tool} zh={zh} />;
    })}</div>}
    {tools.map((t, i) => t.attachment
      ? <RepoImage key={i} path={t.paths[0] || t.name} attachment={t.attachment} />
      : t.paths.filter(p => imagePath.test(p)).map(p => <RepoImage key={i + p} path={p} />))}
  </div>;
}
