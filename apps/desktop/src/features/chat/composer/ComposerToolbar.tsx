import { Ellipsis, Plus } from "lucide-react";
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { CodingPermissionMode } from "../../../api/types";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { AgentModelPopover, type ModelProps } from "./AgentModelPopover";
import { ContextUsagePopover } from "./ContextUsagePopover";
import { EffortPopover } from "./EffortPopover";
import { PermissionPopover } from "./PermissionPopover";
import { useCodingCatalog } from "./useCatalogCache";
import type { Picker } from "./usePickerFocusReturn";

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
  let required = 276 + controls.reduce((acc, c) => acc + c.width, 0);
  for (const control of controls.sort((a, b) => a.priority - b.priority)) {
    if (!compact || width >= required) break;
    if (!hidden.size) required += 32;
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
  const client = useWorkspaceStore((s) => s.client);
  const agent = useWorkspaceStore((s) => s.codingAgents.find((a) => a.id === executor));
  const { catalog } = useCodingCatalog(client, false);
  const entry = catalog.find((c) => c.agent_id === executor);
  const selected = entry?.models.find((m) => (model ? m.id === model : m.is_default));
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
      {!!hidden.size && (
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
      )}
      <div className={more && hidden.size ? "mc-float mc-overflow" : "contents"}>
        {hidden.has("reference") && more && add}
        {hidden.has("permission") && permissionMenu}
        {hidden.has("effort") && effortMenu}
        {hidden.has("usage") && usage}
      </div>
      <AgentModelPopover {...options} picker={picker} />
      {!hidden.has("effort") && effortMenu}
      {!hidden.has("usage") && usage}
      {children}
    </div>
  );
}
