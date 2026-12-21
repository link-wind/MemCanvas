import { useState } from "react";
import type { DraftPlanItemInput } from "../../api/types";

export function emptyItem(index: number, executor: string, model: string): DraftPlanItemInput {
  return {
    item_key: `item_${index}`,
    title: "",
    role: "",
    prompt: "",
    depends_on: [],
    node_refs: [],
    executor,
    provider: "",
    model,
    max_steps: 32,
    execution_location: "direct",
    permission_mode: "read-only",
    allowed_scope: [],
    hard_path_isolation: false,
    inputs: [],
    acceptance_criteria: [],
    expected_handoff: [],
  };
}

export function parseCsv(value: string): string[] {
  return value
    .split(/[,\n]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

// Keep the separator and caret while typing, but always save parsed values.
export function ListInput({ value, placeholder, onChange }: {
  value: string;
  placeholder: string;
  onChange: (items: string[]) => void;
}) {
  const [text, setText] = useState<string | null>(null);
  return (
    <input
      type="text"
      className="coord-input"
      value={text ?? value}
      placeholder={placeholder}
      onChange={(e) => {
        setText(e.target.value);
        onChange(parseCsv(e.target.value));
      }}
      onBlur={() => setText(null)}
    />
  );
}
