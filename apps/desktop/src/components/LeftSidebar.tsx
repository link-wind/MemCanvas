import { AlertTriangle, Check, GitCompare, PackagePlus, Plus } from "lucide-react";
import { useMemo } from "react";

import type { CapsuleModel } from "../api/types";
import { TRANSLATIONS } from "../i18n/translations";
import { useCanvasStore } from "../stores/useCanvasStore";
import { useModalStore } from "../stores/useModalStore";
import { useWorkspaceStore } from "../stores/useWorkspaceStore";
import { Badge, Button, cn, IconButton } from "./ui";

export function LeftSidebar() {
  const locale = useWorkspaceStore((s) => s.locale);
  const canvases = useWorkspaceStore((s) => s.canvases);
  const capsules = useWorkspaceStore((s) => s.capsules);
  const leftSidebarOpen = useWorkspaceStore((s) => s.leftSidebarOpen);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const detail = useCanvasStore((s) => s.detail);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const importCapsule = useCanvasStore((s) => s.importCapsule);

  const openCreateCanvasModal = useModalStore((s) => s.openCreateCanvasModal);
  const openPackModal = useModalStore((s) => s.openPackModal);
  const openDiffModal = useModalStore((s) => s.openDiffModal);

  const t = TRANSLATIONS[locale];

  const importedCapsuleIds = useMemo(
    () => new Set(detail?.imports.map((imp) => imp.capsule_id) ?? []),
    [detail]
  );

  // Group capsules by source_canvas_id so we can offer version Diff when >=2 versions exist.
  const siblingsBySource = useMemo(() => {
    const map = new Map<string, CapsuleModel[]>();
    for (const cap of capsules) {
      const list = map.get(cap.source_canvas_id) ?? [];
      list.push(cap);
      map.set(cap.source_canvas_id, list);
    }
    for (const list of map.values()) {
      list.sort((a, b) => a.source_version - b.source_version);
    }
    return map;
  }, [capsules]);

  if (!leftSidebarOpen) return null;

  return (
    <aside
      aria-label={t.canvases}
      className="flex w-[240px] shrink-0 flex-col overflow-y-auto border-r border-border-subtle bg-surface-subtle"
    >
      {/* Canvases section */}
      <section className="border-b border-border-subtle p-3">
        <div className="mb-2 flex items-center justify-between px-1">
          <h2 className="m-0 text-xs font-medium text-ink-muted">
            {t.canvases}
            <span className="mc-tabular ml-1 text-ink-faint">({canvases.length})</span>
          </h2>
          <IconButton aria-label={t.newCanvas} size="sm" onClick={openCreateCanvasModal}>
            <Plus size={14} aria-hidden="true" />
          </IconButton>
        </div>

        <ul className="m-0 flex list-none flex-col gap-1 p-0" role="list">
          {canvases.map((c) => {
            const isActive = c.id === activeCanvasId;
            return (
              <li key={c.id}>
                <button
                  type="button"
                  onClick={() => void selectCanvas(c.id)}
                  className={cn(
                    "w-full rounded-sm border px-2.5 py-2 text-left transition-colors duration-150 cursor-pointer",
                    isActive
                      ? "border-border-default bg-surface shadow-xs"
                      : "border-transparent bg-transparent hover:bg-surface-muted"
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={cn(
                        "truncate text-xs",
                        isActive ? "font-semibold text-ink-primary" : "font-medium text-ink-secondary"
                      )}
                    >
                      {c.title}
                    </span>
                    <span className="mc-tabular shrink-0 font-mono text-[11px] text-ink-muted">
                      v{c.latest_version}
                    </span>
                  </div>
                  <div className="mt-0.5 truncate font-mono text-[11px] text-ink-faint">
                    {c.id}
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      </section>

      {/* Capsules library section */}
      <section className="flex-1 p-3">
        <div className="mb-2 flex items-center justify-between px-1">
          <h2 className="m-0 text-xs font-medium text-ink-muted">
            {t.capsuleLibrary}
            <span className="mc-tabular ml-1 text-ink-faint">({capsules.length})</span>
          </h2>
          <Button
            variant="ghost"
            size="sm"
            disabled={!detail}
            onClick={openPackModal}
            className="h-7 px-2 text-capsule-ink hover:bg-capsule-bg"
          >
            <PackagePlus size={14} aria-hidden="true" />
            <span>{t.packCurrent}</span>
          </Button>
        </div>

        <ul className="m-0 flex list-none flex-col gap-2 p-0" role="list">
          {capsules.map((cap) => {
            const isImported = importedCapsuleIds.has(cap.id);
            const isSameSource = detail?.canvas.id === cap.source_canvas_id;
            const siblings = siblingsBySource.get(cap.source_canvas_id) ?? [];
            const otherVersion =
              siblings.length >= 2
                ? siblings.find((s) => s.id !== cap.id) ?? null
                : null;
            const caveatCount = cap.system_caveat_refs.length;

            return (
              <li
                key={cap.id}
                className="rounded-md border border-border-subtle bg-surface p-2.5 shadow-xs"
              >
                <div className="flex items-center justify-between gap-1.5">
                  <span className="truncate font-mono text-xs font-semibold text-ink-primary">
                    {cap.source_canvas_id}@v{cap.source_version}
                  </span>
                  {caveatCount > 0 ? (
                    <Badge tone="warning" pill className="mc-tabular">
                      <AlertTriangle size={11} aria-hidden="true" />
                      {caveatCount}
                    </Badge>
                  ) : (
                    <Badge tone="success" pill>
                      <Check size={11} aria-hidden="true" />
                    </Badge>
                  )}
                </div>

                <p className="m-0 mt-1 line-clamp-2 text-xs text-ink-secondary leading-snug">
                  {cap.contract.purpose}
                </p>

                <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-border-subtle pt-2">
                  <div className="flex items-center gap-1.5">
                    {otherVersion ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-6 min-h-6 px-1.5 text-[11px]"
                        onClick={() => openDiffModal(otherVersion.id, cap.id)}
                      >
                        <GitCompare size={12} aria-hidden="true" />
                        {t.compareBtn}
                      </Button>
                    ) : (
                      <span className="mc-tabular text-[11px] text-ink-faint">
                        {t.caveatsMeta(caveatCount, cap.lint_warnings.length)}
                      </span>
                    )}
                  </div>

                  {isImported ? (
                    <span className="text-[11px] font-medium text-ink-faint">
                      {t.importedTag}
                    </span>
                  ) : (
                    <Button
                      variant="secondary"
                      size="sm"
                      className="h-6 min-h-6 px-2 text-[11px]"
                      disabled={!detail || isSameSource}
                      onClick={async () => {
                        const ok = await importCapsule(cap.id);
                        if (ok) {
                          pushToast(
                            `${t.importBtn}: ${cap.source_canvas_id}@v${cap.source_version}`,
                            "success"
                          );
                        }
                      }}
                    >
                      {t.importBtn}
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      </section>
    </aside>
  );
}
