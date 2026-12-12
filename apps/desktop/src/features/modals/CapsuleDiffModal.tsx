import { useEffect, useState } from "react";

import type { MemCanvasApiClient } from "../../api/client";
import { Badge, Button, Dialog } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

type CapsuleDetails = Awaited<ReturnType<MemCanvasApiClient["getCapsule"]>>;
const caveatKey = (ref: string) => ref.replace(/@(?:HEAD|v\d+):/, ":");

export function CapsuleDiffModal() {
  const pair = useModalStore((s) => s.diffCapsulePair);
  const close = useModalStore((s) => s.closeDiffModal);

  const locale = useWorkspaceStore((s) => s.locale);
  const client = useWorkspaceStore((s) => s.client);
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir);
  const canvases = useWorkspaceStore((s) => s.canvases);
  const t = TRANSLATIONS[locale];
  const zh = locale === "zh";
  const [details, setDetails] = useState<[CapsuleDetails, CapsuleDetails] | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    setDetails(null);
    setError(false);
    if (!pair || !client) return;
    let current = true;
    void Promise.all([client.getCapsule(pair[0]), client.getCapsule(pair[1])]).then((result) => {
      if (current) setDetails(result);
    }).catch(() => {
      if (current) setError(true);
    });
    return () => { current = false; };
  }, [pair, client, workspaceDir]);

  const leftCap = details?.[0].capsule;
  const rightCap = details?.[1].capsule;
  const sourceTitle = canvases.find((canvas) => canvas.id === leftCap?.source_canvas_id)?.title;
  const unknownNode = zh ? "节点已不可用" : "Node unavailable";

  return (
    <Dialog
      open={Boolean(pair)}
      onClose={close}
      title={sourceTitle ? `${t.diffModalTitle} · ${sourceTitle}` : t.diffModalTitle}
      description={leftCap && rightCap ? `v${leftCap.source_version} → v${rightCap.source_version}` : undefined}
      size="md"
      footer={
        <Button variant="primary" size="md" onClick={close}>
          {t.dismiss}
        </Button>
      }
    >
      {!details ? (
        <p role={error || !client ? "alert" : "status"} className="p-5 text-sm text-ink-muted">
          {error || !client
            ? (zh ? "无法读取胶囊版本。重新打开比较可重试。" : "Could not load capsule versions. Reopen the comparison to retry.")
            : (zh ? "正在读取胶囊版本…" : "Loading capsule versions…")}
        </p>
      ) : (
        <div className="grid grid-cols-1 gap-3 bg-surface-subtle p-5 sm:grid-cols-2">
          {details.map(({ capsule: cap, snapshot, caveat_titles }, idx) => {
            const other = details[1 - idx].capsule;
            const otherNodes = new Set(other.contract.exported_node_ids);
            const otherCaveats = new Set(other.system_caveat_refs.map(caveatKey));
            const titles = new Map(snapshot.nodes.map((node) => [node.id, node.title]));
            const changeTone = idx === 0 ? "danger" : "success";
            const changeLabel = idx === 0 ? (zh ? "移除" : "Removed") : (zh ? "新增" : "Added");
            return (
              <div
                key={cap.id}
                className="space-y-2.5 rounded-md border border-border-default bg-surface p-3.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-semibold text-ink-primary">
                    {idx === 0 ? (zh ? "原版本" : "Base") : (zh ? "目标版本" : "Target")} · v{cap.source_version}
                  </span>
                  <Badge tone={cap.lint_warnings.length > 0 ? "warning" : "success"} pill>
                    {cap.lint_warnings.length > 0
                      ? `${cap.lint_warnings.length} ${zh ? "条警告" : "warnings"}`
                      : t.contractClean}
                  </Badge>
                </div>

                <p className="m-0 text-xs leading-relaxed text-ink-secondary">{cap.contract.purpose}</p>

                <div className="space-y-1 border-t border-border-subtle pt-2 text-xs">
                  <div className="font-medium text-ink-muted">
                    {zh ? "导出节点" : "Exported nodes"} ({cap.contract.exported_node_ids.length})
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {cap.contract.exported_node_ids.map((id) => {
                      const changed = !otherNodes.has(id);
                      return (
                        <Badge
                          key={id}
                          wrap
                          tone={changed ? changeTone : "neutral"}
                        >
                          {changed && `${changeLabel} · `}
                          {titles.get(id) ?? unknownNode}
                        </Badge>
                      );
                    })}
                  </div>
                </div>

                <div className="space-y-1 border-t border-border-subtle pt-2 text-xs">
                  <div className="font-medium text-ink-muted">
                    {zh ? "注意事项" : "Caveats"} ({cap.contract.caveats_and_assumptions.length})
                  </div>
                  {cap.contract.caveats_and_assumptions.map((c, i) => (
                    <div key={i} className="rounded-sm bg-surface-subtle px-2 py-1 text-ink-secondary">
                      {c.condition}
                    </div>
                  ))}
                </div>
                <div className="space-y-1 border-t border-border-subtle pt-2 text-xs">
                  <div className="font-medium text-ink-muted">
                    {zh ? "系统注意事项引用" : "System caveat references"} ({cap.system_caveat_refs.length})
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {cap.system_caveat_refs.map((ref) => {
                      const changed = !otherCaveats.has(caveatKey(ref));
                      return (
                        <Badge key={ref} wrap tone={changed ? changeTone : "neutral"}>
                          {changed && `${changeLabel} · `}
                          {caveat_titles?.[ref] ?? unknownNode}
                        </Badge>
                      );
                    })}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Dialog>
  );
}
