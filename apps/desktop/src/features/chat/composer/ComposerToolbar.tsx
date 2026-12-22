import { Ellipsis, Plus, SlidersHorizontal } from "lucide-react";
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { CodingPermissionMode, CodingTransport, ExecutionLocation } from "../../../api/types";
import { SelectMenu } from "../../../components/ui";
import { useAgentThreadsStore } from "../../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { AgentModelPopover, type ModelProps } from "./AgentModelPopover";
import { ContextUsagePopover } from "./ContextUsagePopover";
import { EffortPopover } from "./EffortPopover";
import { PermissionPopover } from "./PermissionPopover";
import { useAgentCatalogEntry } from "./useCatalogCache";
import type { Picker } from "./usePickerFocusReturn";
import { resolveModel } from "../../modelCatalog";

export interface ToolbarOptions extends ModelProps {
  permissions: CodingPermissionMode[];
  permission: CodingPermissionMode;
  onPermission: (mode: CodingPermissionMode) => void;
}

// Reserve readable model space before collapsing secondary controls into overflow.
function layout(width: number, permissions: boolean, hasEffort: boolean) {
  const compact = width < 520;
  const hidden = new Set<string>();
  const controls = [
    { id: "usage", priority: 0, width: 32 },
    ...(hasEffort ? [{ id: "effort", priority: 4, width: 72 }] : []),
    ...(permissions ? [{ id: "permission", priority: 5, width: 52 }] : []),
    { id: "reference", priority: 6, width: 36 },
  ];
  let required = 308 + controls.reduce((acc, c) => acc + c.width, 0);
  for (const control of controls.sort((a, b) => a.priority - b.priority)) {
    if (!compact || width >= required) break;
    hidden.add(control.id);
    required -= control.width;
  }
  return { compact, hidden };
}

export function ComposerToolbar({
  options,
  picker,
  children,
}: {
  options: ToolbarOptions;
  picker: Picker;
  children: ReactNode;
}) {
  const { zh, sessionId, permissions, permission, onPermission, executor, running, supportsModel, model } =
    options;
  const agent = useWorkspaceStore((s) => s.codingAgents.find((a) => a.id === executor));
  const entry = useAgentCatalogEntry(executor);
  const selected = resolveModel(entry, model);
  const hasEffort = supportsModel && Boolean(selected?.efforts.length);

  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  useLayoutEffect(() => {
    if (!ref.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entryItem]) => {
      if (entryItem.contentRect.width > 0) setWidth(entryItem.contentRect.width);
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);

  const { compact, hidden } = layout(width, !!permissions.length, hasEffort);
  const more = picker.panel === "more";
  const reference = zh ? "引用文件或节点" : "Reference a file or node";
  const add = (
    <button
      type="button"
      className="chat-secondary"
      aria-label={reference}
      title={reference}
      data-priority="6"
      onMouseDown={(e) => e.preventDefault()}
      onClick={() => picker.open("reference")}
    >
      <Plus size={17} />
      {hidden.has("reference") && reference}
    </button>
  );
  const permissionMenu = !!permissions.length && (
    <PermissionPopover
      zh={zh}
      picker={picker}
      permission={permission}
      permissions={permissions}
      select={onPermission}
      agent={agent?.name ?? executor}
      notes={agent?.permission_notes}
      running={running}
      hidden={hidden.has("permission")}
    />
  );
  const effortMenu = (
    <EffortPopover
      zh={zh}
      executor={executor}
      model={model}
      reasoning_effort={options.reasoning_effort}
      supportsModel={supportsModel}
      changing={options.changing}
      hidden={hidden.has("effort")}
      picker={picker}
      save={options.save}
    />
  );
  const usage = (
    <ContextUsagePopover
      sessionId={sessionId}
      zh={zh}
      picker={picker}
      hidden={hidden.has("usage")}
    />
  );

  return (
    <div ref={ref} className="chat-bar" data-compact={compact}>
      {!hidden.has("reference") && add}
      {!hidden.has("permission") && permissionMenu}
      <button
        type="button"
        className="chat-secondary"
        aria-label={zh ? "更多选项" : "More options"}
        aria-expanded={more}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => (more ? picker.close() : picker.open("more"))}
      >
        <Ellipsis size={17} />
      </button>
      <div className={more ? "mc-float mc-overflow" : "contents"}>
        {hidden.has("reference") && more && add}
        {hidden.has("permission") && permissionMenu}
        {hidden.has("effort") && effortMenu}
        {hidden.has("usage") && usage}
        {more && (
          <button type="button" className="chat-secondary" onClick={() => picker.open("runtime")}>
            <SlidersHorizontal size={15} aria-hidden="true" />
            {zh ? "会话运行设置…" : "Session runtime settings…"}
          </button>
        )}
      </div>
      {picker.panel === "runtime" && <RuntimeSettings {...options} />}
      <AgentModelPopover {...options} picker={picker} />
      {!hidden.has("effort") && effortMenu}
      {!hidden.has("usage") && usage}
      {children}
    </div>
  );
}

function RuntimeSettings({ sessionId, executor, zh, running }: ModelProps) {
  const agent = useWorkspaceStore(s => s.codingAgents.find(a => a.id === executor));
  const git = useWorkspaceStore(s => s.repoStatus?.is_git_repo);
  const draft = useAgentThreadsStore(s => s.composerBySession[sessionId]);
  const configure = useAgentThreadsStore(s => s.configure);
  const transport = zh ? "协议" : "Transport";
  const location = zh ? "执行位置" : "Execution location";
  const auto = { value: "auto", label: zh ? "自动" : "Auto" } as const;
  const protocols: { value: CodingTransport; label: string }[] = [auto];
  if (agent?.supports_app_server) protocols.push({ value: "app-server", label: "App Server" });
  if (agent?.supports_stream_json || agent?.supports_app_server) {
    protocols.push({ value: "stream-json", label: agent.supports_app_server ? "exec" : "stream-json" });
  }
  if (agent?.supports_acp) protocols.push({ value: "acp", label: "ACP" });

  return (
    <div className="mc-float mc-runtime">
      <strong>{zh ? "会话运行设置" : "Session runtime settings"}</strong>
      {running && <p>{zh ? "下一回合生效" : "Applies next turn"}</p>}
      {(agent?.supports_acp || agent?.supports_app_server) && (
        <div>
          {transport}
          <SelectMenu<CodingTransport> ariaLabel={transport} placement="top" size="xs"
            options={protocols} value={draft?.transport ?? "auto"}
            onSelect={value => configure(sessionId, { transport: value })} />
        </div>
      )}
      {git && (
        <div>
          {location}
          <SelectMenu<ExecutionLocation | "auto"> ariaLabel={location} placement="top" size="xs"
            options={[
              auto,
              { value: "direct", label: zh ? "本机工作区" : "Local workspace" },
              { value: "worktree", label: zh ? "隔离工作树" : "Isolated worktree" },
            ]} value={draft?.location ?? "auto"}
            onSelect={value => configure(sessionId, { location: value === "auto" ? undefined : value })} />
        </div>
      )}
      <button type="button" className="chat-secondary" autoFocus
        onClick={() => configure(sessionId, { location: undefined, transport: "auto" })}>
        {zh ? "恢复自动" : "Reset to auto"}
      </button>
    </div>
  );
}
