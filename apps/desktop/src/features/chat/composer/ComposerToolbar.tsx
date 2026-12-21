import { Ellipsis, Plus } from "lucide-react";
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { CodingPermissionMode } from "../../../api/types";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { AgentModelPopover, type ModelProps } from "./AgentModelPopover";
import { PermissionPopover } from "./PermissionPopover";
import { ContextUsagePopover } from "./ContextUsagePopover";
import type { Picker } from "./usePickerFocusReturn";

export interface ToolbarOptions extends ModelProps {
  permissions: CodingPermissionMode[];
  permission: CodingPermissionMode;
  onPermission: (mode: CodingPermissionMode) => void;
}

// Reserve readable model space before collapsing the secondary actions.
function layout(width: number, permissions: boolean) {
  const compact = width < 520;
  const hidden = new Set<string>();
  const controls = [
    { id: "usage", priority: 0, width: 36 },
    ...(permissions ? [{ id: "permission", priority: 5, width: 36 }] : []),
    { id: "reference", priority: 6, width: 36 },
  ];
  let required = 252 + 36 + controls.length * 36;
  for (const control of controls.sort((a, b) => a.priority - b.priority)) {
    if (!compact || width >= required) break;
    if (!hidden.size) required += 32;
    hidden.add(control.id);
    required -= control.width;
  }
  return { compact, hidden };
}

export function ComposerToolbar({ options, picker, children }: {
  options: ToolbarOptions; picker: Picker; children: ReactNode;
}) {
  const { zh, sessionId, permissions, permission, onPermission, executor, running } = options;
  const agent = useWorkspaceStore(s => s.codingAgents.find(a => a.id === executor));
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  useLayoutEffect(() => {
    if (!ref.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0) setWidth(entry.contentRect.width);
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  const { compact, hidden } = layout(width, !!permissions.length);
  const more = picker.panel === "more";
  const reference = zh ? "引用文件或节点" : "Reference a file or node";
  const add = <button className="chat-secondary" aria-label={reference} title={reference} data-priority="6"
    onMouseDown={e => e.preventDefault()} onClick={() => picker.open("reference")}>
    <Plus size={17} />{hidden.has("reference") && reference}
  </button>;
  const permissionMenu = !!permissions.length && <PermissionPopover zh={zh} picker={picker}
    permission={permission} permissions={permissions} select={onPermission} agent={agent?.name ?? executor}
    notes={agent?.permission_notes} running={running} hidden={hidden.has("permission")} />;
  const usage = <ContextUsagePopover sessionId={sessionId} zh={zh} picker={picker} hidden={hidden.has("usage")} />;
  return <div ref={ref} className="chat-bar" data-compact={compact}>
    {!hidden.has("reference") && add}
    {!hidden.has("permission") && permissionMenu}
    {!!hidden.size && <button className="chat-secondary" aria-label={zh ? "更多选项" : "More options"}
      aria-expanded={more} onMouseDown={e => e.preventDefault()}
      onClick={() => more ? picker.close() : picker.open("more")}><Ellipsis size={17} /></button>}
    <div className={more && hidden.size ? "mc-float mc-overflow" : "contents"}>
      {hidden.has("reference") && more && add}
      {hidden.has("permission") && permissionMenu}
      {hidden.has("usage") && usage}
    </div>
    <AgentModelPopover {...options} picker={picker} />
    {!hidden.has("usage") && usage}
    {children}
  </div>;
}
