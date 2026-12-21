import { ArrowUpRight, Code2, ExternalLink, Maximize2, Pin, Plug, RefreshCw } from "lucide-react";
import { Badge, Button, cn, Input, SelectMenu } from "../../components/ui";
import { NodeKindPicker } from "../../components/NodeKindPicker";
import { type useNodeInspector } from "./useNodeInspector";

export function NodeFields(model: NonNullable<ReturnType<typeof useNodeInspector>>) {
  const {
    locale, gitBound, pushToast, importCapsule, drillIntoCanvas, expandCapsule, toggleNodePinToContext,
    updateNodeMetadata, resolveSourceRef, sendNodeToCodeAgent, agentRunning, t, isReplay, selectedNode,
    isPinnedToContext, selectedCapsule, newerCapsuleAvailable, saveState, edit, flush, retry, reload,
    setShowSourceField, showSourceField, upgradingCapsule, setUpgradingCapsule, titleInputRef,
    editKind, editTitle, editContent, editProgress, editSourceRef, progressOptions, zoneOptions,
    currentZone, hasExtensionPoint, currentExtLabel,
  } = model;
  return (<>
        <section className="space-y-3.5 px-4 py-3.5">
          {selectedNode.kind === "capsule" && (
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <Badge tone="capsule">
                  {t.nodeKinds.capsule}
                  {selectedCapsule ? ` · v${selectedCapsule.source_version}` : ""}
                </Badge>
                {selectedCapsule && (
                  <div className="flex items-center gap-1.5">
                    <Button
                      variant="secondary"
                      size="xs"
                      onClick={() => void expandCapsule(selectedCapsule.id, selectedNode.title)}
                    >
                      <Maximize2 size={12} aria-hidden="true" />
                      {locale === "zh" ? "快照" : "Preview"}
                    </Button>
                    <Button
                      variant="primary"
                      size="xs"
                      onClick={() => void drillIntoCanvas(selectedCapsule.source_canvas_id)}
                    >
                      <ArrowUpRight size={12} aria-hidden="true" />
                      {locale === "zh" ? "钻入子画布" : "Open"}
                    </Button>
                  </div>
                )}
              </div>

              {!isReplay && newerCapsuleAvailable && (
                <div className="flex items-center justify-between gap-2 rounded-sm border border-warning-border bg-warning-bg px-2.5 py-2 text-xs text-warning-ink">
                  <span className="truncate">
                    {locale === "zh"
                      ? `子画布已有新版 v${newerCapsuleAvailable.source_version}`
                      : `Newer v${newerCapsuleAvailable.source_version} available`}
                  </span>
                  <button
                    type="button"
                    disabled={upgradingCapsule}
                    onClick={async () => {
                      setUpgradingCapsule(true);
                      const ok = await importCapsule(newerCapsuleAvailable.id, selectedNode.id);
                      setUpgradingCapsule(false);
                      if (ok) {
                        pushToast(
                          locale === "zh"
                            ? `已升级到 v${newerCapsuleAvailable.source_version}`
                            : `Upgraded to v${newerCapsuleAvailable.source_version}`,
                          "success"
                        );
                      }
                    }}
                    className="inline-flex shrink-0 items-center gap-1 rounded-sm bg-accent-primary px-2 py-1 text-xs font-semibold text-accent-primary-ink hover:bg-accent-primary-hover cursor-pointer disabled:opacity-50"
                  >
                    <RefreshCw size={11} aria-hidden="true" />
                    <span>
                      {locale === "zh"
                        ? `升级到 v${newerCapsuleAvailable.source_version}`
                        : `Upgrade to v${newerCapsuleAvailable.source_version}`}
                    </span>
                  </button>
                </div>
              )}
            </div>
          )}

          {/* Primary Document Surface: Title & Description right at the top */}
          <div className="space-y-1.5">
            <label htmlFor="node-insp-title" className="sr-only">
              {t.fieldTitle}
            </label>
            <input
              ref={titleInputRef}
              id="node-insp-title"
              value={isReplay ? selectedNode.title : editTitle}
              readOnly={isReplay || selectedNode.kind === "capsule"}
              onChange={(e) => edit("title", e.target.value)}
              onBlur={flush}
              placeholder={t.nodeTitlePlaceholder}
              className="w-[calc(100%+12px)] -mx-1.5 rounded-sm border border-transparent bg-transparent px-1.5 py-1 text-[16px] leading-snug font-semibold tracking-[-0.01em] text-ink-primary transition-colors hover:bg-surface-subtle focus:border-border-default focus:bg-surface read-only:cursor-default read-only:hover:bg-transparent"
            />

            <label htmlFor="node-insp-content" className="sr-only">
              {t.fieldContent}
            </label>
            <textarea
              id="node-insp-content"
              rows={3}
              value={isReplay ? selectedNode.content : editContent}
              readOnly={isReplay || selectedNode.kind === "capsule"}
              onChange={(e) => edit("content", e.target.value)}
              onBlur={flush}
              placeholder={locale === "zh" ? "补充说明、设计约束或接口约定..." : "Add notes, constraints, or contracts..."}
              className="w-[calc(100%+12px)] -mx-1.5 resize-y rounded-sm border border-transparent bg-transparent px-1.5 py-1 text-[13.5px] leading-relaxed text-ink-secondary transition-colors hover:bg-surface-subtle focus:border-border-default focus:bg-surface read-only:cursor-default read-only:hover:bg-transparent"
            />
          </div>

          {!isReplay && (saveState === "conflict" || saveState === "error" || saveState === "invalid") && (
            <div className="space-y-2 rounded-sm border border-warning-border bg-warning-bg p-2.5 text-xs text-warning-ink">
              <p role="alert" className="m-0">
                {saveState === "conflict"
                  ? (locale === "zh" ? "画布版本已变化，草稿仍在。可用最新版本重试保存，或重新载入已保存的内容。" : "The canvas changed. Your draft is kept. Retry on the latest revision or reload the saved version.")
                  : saveState === "invalid"
                    ? (locale === "zh" ? "请输入节点标题后保存。" : "Enter a node title to save.")
                    : (locale === "zh" ? "保存失败，草稿仍在。" : "Save failed. Your draft is kept.")}
              </p>
              {saveState !== "invalid" && (
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" onClick={retry}>{locale === "zh" ? "重试保存" : "Retry save"}</Button>
                  <Button size="sm" variant="ghost" onClick={reload}>{locale === "zh" ? "重新载入" : "Reload saved version"}</Button>
                </div>
              )}
            </div>
          )}

          {/* Linear-Style Compact Property Table */}
          {isReplay ? (
            <div className="flex flex-wrap items-center gap-1.5 border-t border-border-subtle pt-3">
              <Badge tone={selectedNode.kind}>{t.nodeKinds[selectedNode.kind]}</Badge>
              {selectedNode.progress && (
                <Badge tone="neutral">{t.nodeProgress[selectedNode.progress]}</Badge>
              )}
              {currentZone && (
                <Badge tone="neutral">{currentZone.toUpperCase()}</Badge>
              )}
            </div>
          ) : (
            <div className="space-y-2.5 border-t border-border-subtle pt-3">
              {selectedNode.kind !== "capsule" && (
                <NodeKindPicker
                  key={selectedNode.id}
                  locale={locale}
                  kind={editKind}
                  onChange={(kind) => edit("kind", kind, true)}
                />
              )}

              <dl className="m-0 space-y-2 text-xs">
                {selectedNode.kind !== "capsule" && (
                  <div className="grid grid-cols-[64px_minmax(0,1fr)] items-center gap-2">
                    <dt className="font-medium text-ink-muted">{locale === "zh" ? "状态" : "Status"}</dt>
                    <dd className="m-0 flex items-center gap-1.5">
                      <SelectMenu
                        ariaLabel="Progress"
                        value={editProgress}
                        options={progressOptions}
                        onSelect={(p) => edit("progress", p || null, true)}
                        size="xs"
                        variant="subtle"
                      />
                    </dd>
                  </div>
                )}

                <div className="grid grid-cols-[64px_minmax(0,1fr)] items-center gap-2">
                  <dt className="font-medium text-ink-muted">{locale === "zh" ? "分区" : "Zone"}</dt>
                  <dd className="m-0 flex items-center gap-1.5">
                    <SelectMenu
                      ariaLabel="Blueprint Zone"
                      value={currentZone}
                      options={zoneOptions}
                      onSelect={(z) => void updateNodeMetadata(selectedNode.id, { zone: z || null })}
                      size="xs"
                      variant="subtle"
                    />
                  </dd>
                </div>

                <div className="grid grid-cols-[64px_minmax(0,1fr)] items-center gap-2">
                  <dt className="font-medium text-ink-muted">{locale === "zh" ? "标记" : "Flags"}</dt>
                  <dd className="m-0 flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      aria-pressed={isPinnedToContext}
                      onClick={() => void toggleNodePinToContext(selectedNode.id)}
                      title={
                        locale === "zh"
                          ? "固定到 Agent 常驻上下文"
                          : "Pin node into permanent Agent context"
                      }
                      className={cn(
                        "inline-flex h-7 items-center gap-1 rounded-sm border px-2 text-xs font-medium transition-colors cursor-pointer",
                        isPinnedToContext
                          ? "border-accent-link/30 bg-evidence-bg text-accent-link"
                          : "border-border-subtle bg-surface-subtle text-ink-muted hover:text-ink-primary"
                      )}
                    >
                      <Pin size={12} aria-hidden="true" />
                      <span>{locale === "zh" ? (isPinnedToContext ? "已常驻" : "常驻") : isPinnedToContext ? "Pinned" : "Pin"}</span>
                    </button>

                    <button
                      type="button"
                      aria-pressed={hasExtensionPoint}
                      onClick={() =>
                        void updateNodeMetadata(selectedNode.id, {
                          extension_point: hasExtensionPoint ? null : true,
                        })
                      }
                      className={cn(
                        "inline-flex h-7 items-center gap-1 rounded-sm border px-2 text-xs font-medium transition-colors cursor-pointer",
                        hasExtensionPoint
                          ? "border-dashed border-warning-border bg-warning-bg text-warning-ink"
                          : "border-border-subtle bg-surface-subtle text-ink-muted hover:text-ink-primary"
                      )}
                    >
                      <Plug size={12} aria-hidden="true" />
                      <span>
                        {locale === "zh"
                          ? hasExtensionPoint
                            ? "已标扩展点"
                            : "扩展点"
                          : hasExtensionPoint
                            ? "Ext Point"
                            : "Ext Point"}
                      </span>
                    </button>

                    {selectedNode.kind !== "capsule" && !showSourceField && (
                      <button
                        type="button"
                        onClick={() => setShowSourceField(true)}
                        className="inline-flex h-7 items-center rounded-sm px-2 text-xs font-medium text-ink-muted transition-colors hover:bg-surface-subtle hover:text-ink-primary cursor-pointer"
                      >
                        + {locale === "zh" ? "出处" : "Source"}
                      </button>
                    )}
                  </dd>
                </div>

                {hasExtensionPoint && (
                  <div className="grid grid-cols-[64px_minmax(0,1fr)] items-center gap-2">
                    <dt className="font-medium text-ink-muted">{locale === "zh" ? "接口" : "Contract"}</dt>
                    <dd className="m-0">
                      <Input
                        key={`${selectedNode.id}:ext:${currentExtLabel}`}
                        fieldSize="xs"
                        defaultValue={currentExtLabel}
                        placeholder={
                          locale === "zh"
                            ? "扩展点接口名（如 PlaybackAdapter）"
                            : "Extension interface name (optional)"
                        }
                        onBlur={(e) => {
                          const next = e.target.value.trim();
                          if (next !== currentExtLabel) {
                            void updateNodeMetadata(selectedNode.id, {
                              extension_point: next || true,
                            });
                          }
                        }}
                        className="font-mono"
                      />
                    </dd>
                  </div>
                )}
              </dl>
            </div>
          )}

          {selectedNode.kind !== "capsule" && showSourceField && (
            <div className="grid grid-cols-[64px_minmax(0,1fr)] items-center gap-2 text-xs">
              <span className="font-medium text-ink-muted">{locale === "zh" ? "出处" : "Source"}</span>
              <div className="flex items-center gap-1.5">
                <Input
                  fieldSize="xs"
                  value={isReplay ? (selectedNode.source_ref ?? "") : editSourceRef}
                  readOnly={isReplay}
                  onChange={(e) => {
                    if (!isReplay) edit("source_ref", e.target.value);
                  }}
                  onBlur={() => {
                    if (!isReplay) flush();
                  }}
                  placeholder="doc#chunk / URL"
                  className="flex-1 font-mono read-only:cursor-default read-only:bg-surface-subtle"
                />
                {(isReplay ? selectedNode.source_ref : editSourceRef)?.trim() && (
                  <button
                    type="button"
                    onClick={() => void resolveSourceRef((isReplay ? selectedNode.source_ref ?? "" : editSourceRef).trim())}
                    className="inline-flex h-7 items-center gap-1 rounded-sm border border-border-subtle px-2 text-xs font-medium text-accent-link hover:bg-surface-subtle cursor-pointer"
                  >
                    <ExternalLink size={12} aria-hidden="true" />
                  </button>
                )}
              </div>
            </div>
          )}
          {!isReplay && gitBound && selectedNode.kind !== "capsule" && (
            <Button
              size="sm"
              disabled={agentRunning}
              onClick={() => sendNodeToCodeAgent(selectedNode.title, selectedNode.id)}
            >
              <Code2 size={14} aria-hidden="true" />
              {locale === "zh" ? "用 Code Agent 实现 / 修复" : "Implement with Code Agent"}
            </Button>
          )}
        </section>
  </>);
}
