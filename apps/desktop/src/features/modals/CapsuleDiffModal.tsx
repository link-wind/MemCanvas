import { useMemo } from "react";

import { Badge, Button, Dialog } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function CapsuleDiffModal() {
  const pair = useModalStore((s) => s.diffCapsulePair);
  const close = useModalStore((s) => s.closeDiffModal);

  const locale = useWorkspaceStore((s) => s.locale);
  const capsules = useWorkspaceStore((s) => s.capsules);
  const t = TRANSLATIONS[locale];

  const [leftCap, rightCap] = useMemo(() => {
    if (!pair) return [null, null];
    const a = capsules.find((c) => c.id === pair[0]) ?? null;
    const b = capsules.find((c) => c.id === pair[1]) ?? null;
    if (!a || !b) return [a, b];
    return a.source_version <= b.source_version ? [a, b] : [b, a];
  }, [pair, capsules]);

  if (!pair || !leftCap || !rightCap) return null;

  const leftExported = new Set(leftCap.contract.exported_node_ids);
  const rightExported = new Set(rightCap.contract.exported_node_ids);
  const addedNodes = rightCap.contract.exported_node_ids.filter((id) => !leftExported.has(id));
  const removedNodes = leftCap.contract.exported_node_ids.filter((id) => !rightExported.has(id));

  return (
    <Dialog
      open={Boolean(pair)}
      onClose={close}
      title={`${t.diffModalTitle} · ${leftCap.source_canvas_id}`}
      description={`@v${leftCap.source_version} → @v${rightCap.source_version}`}
      size="md"
      footer={
        <Button variant="primary" size="md" onClick={close}>
          {t.dismiss}
        </Button>
      }
    >
      <div className="grid grid-cols-1 gap-3 bg-surface-subtle p-5 sm:grid-cols-2">
        {[leftCap, rightCap].map((cap, idx) => (
          <div
            key={cap.id}
            className="space-y-2.5 rounded-md border border-border-default bg-surface p-3.5"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-xs font-semibold text-ink-primary">
                @v{cap.source_version}
              </span>
              <Badge tone={cap.lint_warnings.length > 0 ? "warning" : "success"} pill>
                {cap.lint_warnings.length > 0
                  ? `${cap.lint_warnings.length} warnings`
                  : t.contractClean}
              </Badge>
            </div>

            <p className="m-0 text-xs leading-relaxed text-ink-secondary">{cap.contract.purpose}</p>

            <div className="space-y-1 border-t border-border-subtle pt-2 text-[11px]">
              <div className="font-medium text-ink-muted">
                Exported ({cap.contract.exported_node_ids.length})
              </div>
              <div className="flex flex-wrap gap-1">
                {cap.contract.exported_node_ids.map((id) => {
                  const isAdded = idx === 1 && addedNodes.includes(id);
                  const isRemoved = idx === 0 && removedNodes.includes(id);
                  return (
                    <Badge
                      key={id}
                      tone={isAdded ? "success" : isRemoved ? "danger" : "neutral"}
                      className="font-mono"
                    >
                      {isAdded ? "+ " : isRemoved ? "- " : ""}
                      {id}
                    </Badge>
                  );
                })}
              </div>
            </div>

            <div className="space-y-1 border-t border-border-subtle pt-2 text-[11px]">
              <div className="font-medium text-ink-muted">
                Caveats ({cap.contract.caveats_and_assumptions.length}) · System Refs (
                {cap.system_caveat_refs.length})
              </div>
              {cap.contract.caveats_and_assumptions.map((c, i) => (
                <div key={i} className="rounded-sm bg-surface-subtle px-2 py-1 text-ink-secondary">
                  {c.condition}
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </Dialog>
  );
}
