import { ChevronDown, Gauge } from "lucide-react";
import type { CodingAgentId } from "../../../api/types";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import type { ModelChoice } from "./AgentModelPopover";
import { useCodingCatalog } from "./useCatalogCache";
import type { Picker } from "./usePickerFocusReturn";

export interface EffortPopoverProps {
  zh: boolean;
  executor: CodingAgentId;
  model: string;
  reasoning_effort: string | null;
  supportsModel: boolean;
  changing: boolean;
  hidden: boolean;
  picker: Picker;
  save: (choice: ModelChoice) => Promise<boolean>;
}

export function EffortPopover({
  zh,
  executor,
  model,
  reasoning_effort,
  supportsModel,
  changing,
  hidden,
  picker,
  save,
}: EffortPopoverProps) {
  const client = useWorkspaceStore((s) => s.client);
  const active = picker.panel === "effort";
  const { catalog } = useCodingCatalog(client, active);
  if (!supportsModel) return null;

  const entry = catalog.find((c) => c.agent_id === executor);
  const selected = entry?.models.find((m) => (model ? m.id === model : m.is_default));
  const efforts = selected?.efforts ?? [];
  if (!efforts.length || !selected) return null;

  const current = reasoning_effort ?? selected.default_effort ?? efforts[0];
  const title = zh ? "推理力度" : "Reasoning effort";

  async function choose(effort: string) {
    if (changing) return;
    if (effort !== reasoning_effort) {
      const ok = await save({ executor, model: selected!.id, reasoning_effort: effort });
      if (!ok) return;
    }
    picker.close();
  }

  return (
    <>
      {(!hidden || picker.panel === "more") && (
        <button
          type="button"
          className="chat-secondary mc-effort-trigger"
          aria-label={title}
          title={`${title}: ${current}`}
          aria-expanded={active}
          aria-haspopup="menu"
          disabled={changing}
          data-priority="4"
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => (active ? picker.close() : picker.open("effort"))}
        >
          <Gauge size={13} />
          <span className="mc-label">{current}</span>
          {!hidden && <ChevronDown size={12} />}
        </button>
      )}
      {active && (
        <div
          className="mc-float mc-glass-popover mc-effort-menu"
          role="menu"
          data-open
          aria-label={title}
        >
          <strong>{title}</strong>
          {efforts.map((effort) => (
            <button
              key={effort}
              type="button"
              role="menuitemradio"
              aria-checked={current === effort}
              disabled={changing}
              onClick={() => void choose(effort)}
            >
              <span>{effort}</span>
              {effort === selected.default_effort && (
                <small>{zh ? "默认" : "Default"}</small>
              )}
            </button>
          ))}
        </div>
      )}
    </>
  );
}
