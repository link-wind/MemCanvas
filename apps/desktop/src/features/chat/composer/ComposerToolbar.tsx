import { Ellipsis, Plus, SlidersHorizontal, X } from "lucide-react";
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { CodingPermissionMode } from "../../../api/types";
import { Tooltip } from "../../../components/ui";
import { useAgentThreadsStore } from "../../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { ComposerPopover } from "./ComposerPopover";
import { ContextUsagePopover } from "./ContextUsagePopover";
import { ModelEffortSwitcher, type ModelProps } from "./ModelEffortSwitcher";
import { PermissionPopover } from "./PermissionPopover";
import type { Picker } from "./usePickerFocusReturn";

export interface ToolbarOptions extends ModelProps {
  permissions: CodingPermissionMode[];
  permission: CodingPermissionMode;
  onPermission: (mode: CodingPermissionMode) => void;
}

// Keep measuring intrinsic widths after collapse so hiding a control cannot
// make the bar oscillate between the two layouts.
function useToolbarLayout() {
  const ref = useRef<HTMLDivElement>(null);
  const [priority, setPriority] = useState(0);
  const [tight, setTight] = useState(false);
  const [usage, setUsage] = useState(false);
  useLayoutEffect(() => {
    const bar = ref.current;
    if (!bar || typeof ResizeObserver === "undefined") return;
    function measure() {
      if (!bar?.clientWidth) return;
      const items = Array.from(bar.children).filter(
        (el): el is HTMLElement => el instanceof HTMLElement && !el.matches(".mc-more") && !!el.offsetWidth,
      );
      setUsage(items.some((item) => item.matches(".mc-usage")));
      const style = getComputedStyle(bar);
      const gap = parseFloat(style.columnGap) || 0;
      // Compact spacing is independent of whether any controls need to move.
      setTight(style.getPropertyValue("--chat-compact").trim() === "1");
      const label = bar.querySelector<HTMLElement>(".mc-model span");
      const natural =
        items.reduce((sum, item) => sum + item.offsetWidth + gap, -gap) +
        (label ? label.scrollWidth - label.offsetWidth : 0);
      if (natural <= bar.clientWidth) {
        setPriority(0);
        return;
      }
      // A collapsed label frees room for the overflow trigger. Hide usage
      // first, then mode and policy only if the remaining row still cannot fit.
      let needed = natural - (label?.scrollWidth ?? 0) + (items[0]?.offsetWidth ?? 0) + gap;
      let next = 1;
      for (const [index, selector] of [".mc-usage", ".mc-mode", ".mc-policy"].entries()) {
        const control = items.find((item) => item.matches(selector));
        if (!control) continue;
        next = index + 2;
        needed -= control.offsetWidth + gap;
        if (needed <= bar.clientWidth) break;
      }
      setPriority(next);
    }
    const observer = new ResizeObserver(measure);
    function observe() {
      if (!bar) return;
      observer.disconnect();
      observer.observe(bar);
      for (const el of bar.children) observer.observe(el);
      measure();
    }
    const mutations = new MutationObserver(observe);
    mutations.observe(bar, { childList: true, characterData: true, subtree: true });
    observe();
    return () => {
      mutations.disconnect();
      observer.disconnect();
    };
  }, []);
  return { ref, priority, usage, tight };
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
  const { zh, sessionId, permissions, permission, onPermission, executor, running } = options;
  const agent = useWorkspaceStore((s) => s.codingAgents.find((a) => a.id === executor));
  const prompt = useAgentThreadsStore((s) => s.draftsBySession[sessionId] ?? "");
  const mode = prompt.match(/^\/(plan|goal)\s+/i);
  const { ref, priority, usage, tight } = useToolbarLayout();
  const more = picker.panel === "more";
  const reference = zh ? "引用文件或节点" : "Reference a file or node";
  const chip = mode && (
    <button
      className="chat-secondary mc-mode"
      type="button"
      onMouseDown={(e) => e.preventDefault()}
      onClick={() => {
        useAgentThreadsStore.getState().setDraft(sessionId, prompt.slice(mode[0].length));
        picker.close();
      }}
    >
      {mode[1].toLowerCase() === "plan" ? "Plan" : "Goal"} <X size={12} />
    </button>
  );

  return (
    <div ref={ref} className="chat-bar" data-compact={tight || priority > 0} data-collapse={priority}>
      <Tooltip content={reference}>
        <button
          type="button"
          className="chat-secondary"
          aria-label={reference}
          aria-expanded={picker.panel === "reference"}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => (picker.panel === "reference" ? picker.close() : picker.open("reference"))}
        >
          <Plus size={17} />
        </button>
      </Tooltip>
      {!!permissions.length && (
        <PermissionPopover
          zh={zh}
          picker={picker}
          permission={permission}
          permissions={permissions}
          select={onPermission}
          agent={agent?.name ?? executor}
          notes={agent?.permission_notes}
          running={running}
        />
      )}
      {chip}
      {priority > 1 && (
        <button
          type="button"
          className="chat-secondary mc-more"
          aria-label={zh ? "更多选项" : "More options"}
          aria-expanded={more}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => (more ? picker.close() : picker.open("more"))}
        >
          <Ellipsis size={17} />
        </button>
      )}
      {more && (
        <ComposerPopover picker={picker} className="mc-overflow" align="start">
          {priority >= 4 && !!permissions.length && (
            <button type="button" className="chat-secondary" onClick={() => picker.open("permission")}>
              {zh ? "权限" : "Permission"}
            </button>
          )}
          {priority >= 3 && chip}
          {usage && (
            <button type="button" className="chat-secondary" onClick={() => picker.open("usage")}>
              {zh ? "上下文用量" : "Context usage"}
            </button>
          )}
          <button type="button" className="chat-secondary" onClick={() => picker.open("runtime")}>
            <SlidersHorizontal size={15} />
            {zh ? "会话运行设置…" : "Session runtime settings…"}
          </button>
        </ComposerPopover>
      )}
      <ModelEffortSwitcher {...options} picker={picker} />
      <ContextUsagePopover sessionId={sessionId} executor={executor} model={options.model} zh={zh} picker={picker} />
      {children}
    </div>
  );
}
