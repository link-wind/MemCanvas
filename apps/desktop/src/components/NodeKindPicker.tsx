import type { NodeKind } from "../api/types";
import { TRANSLATIONS, type Locale } from "../i18n/translations";
import { Disclosure, SegmentedControl } from "./ui";

const primaryKinds: NodeKind[] = ["module", "decision", "evidence"];
const secondaryKinds: NodeKind[] = ["artifact", "reference", "claim", "question"];

const KIND_DOT_CLASS: Record<NodeKind, string> = {
  module: "bg-module-accent",
  decision: "bg-decision-accent",
  evidence: "bg-evidence-accent",
  artifact: "bg-artifact-accent",
  reference: "bg-reference-accent",
  claim: "bg-claim-accent",
  question: "bg-question-accent",
  capsule: "bg-capsule-accent",
};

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
  const label = (k: NodeKind) => ({
    value: k,
    label: t.nodeKinds[k],
    icon: <span className={`h-2 w-2 shrink-0 rounded-full ${KIND_DOT_CLASS[k]}`} aria-hidden="true" />,
  });

  return (
    <div className="space-y-1.5">
      <SegmentedControl
        ariaLabel={zh ? "节点类型" : "Node type"}
        mode="radio"
        value={kind}
        options={primaryKinds.map(label)}
        onChange={onChange}
        size="sm"
        fullWidth
      />
      <Disclosure
        className="text-xs text-ink-secondary"
        summary={moreLabel}
        summaryClassName="rounded-sm py-1"
        trailing={secondaryKinds.includes(kind) && (
          <span className="ml-2 font-semibold text-ink-primary">{t.nodeKinds[kind]}</span>
        )}
      >
        <div className="pt-1">
          <SegmentedControl
            ariaLabel={moreLabel}
            mode="radio"
            value={kind}
            options={secondaryKinds.map(label)}
            onChange={onChange}
            size="xs"
            fullWidth
          />
        </div>
      </Disclosure>
    </div>
  );
}
