import type { NodeKind } from "../api/types";
import { TRANSLATIONS, type Locale } from "../i18n/translations";
import { SegmentedControl } from "./ui";

const primaryKinds: NodeKind[] = ["module", "decision", "evidence"];
const secondaryKinds: NodeKind[] = ["artifact", "reference", "claim", "question"];

export function NodeKindPicker({
  locale,
  kind,
  onChange,
}: {
  locale: Locale;
  kind: NodeKind;
  onChange: (kind: NodeKind) => void;
}) {
  const t = TRANSLATIONS[locale];
  const zh = locale === "zh";
  const moreLabel = zh ? "更多类型" : "More types";
  const label = (k: NodeKind) => ({ value: k, label: t.nodeKinds[k] });

  return (
    <div className="space-y-1.5">
      <SegmentedControl
        ariaLabel={zh ? "节点类型" : "Node type"}
        value={kind}
        options={primaryKinds.map(label)}
        onChange={onChange}
        size="sm"
        fullWidth
      />
      <details className="text-xs text-ink-secondary">
        <summary className="cursor-pointer rounded-sm py-1">
          {moreLabel}
          {secondaryKinds.includes(kind) && (
            <span className="ml-2 font-semibold text-ink-primary">{t.nodeKinds[kind]}</span>
          )}
        </summary>
        <div className="pt-1">
          <SegmentedControl
            ariaLabel={moreLabel}
            value={kind}
            options={secondaryKinds.map(label)}
            onChange={onChange}
            size="xs"
            fullWidth
          />
        </div>
      </details>
    </div>
  );
}
