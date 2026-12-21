import { ChevronRight, Plus, Upload } from "lucide-react";
import { Button, Input, SegmentedControl } from "../../components/ui";
import { type useNodeInspector } from "./useNodeInspector";

export function AttachmentMount(model: NonNullable<ReturnType<typeof useNodeInspector>>) {
  const {
    locale, attachNodeArtifact, uploadWorkspaceArtifact, isReplay, selectedNode, attachMode,
    setAttachMode, newAttTitle, setNewAttTitle, newAttUri, setNewAttUri, newLineStart, setNewLineStart,
    newLineEnd, setNewLineEnd, mounting, handleMountManualAttachment,
  } = model;
  return (<>
          {/* Compact Collapsible Mount Control (hidden in Replay mode) */}
          {!isReplay && (
            <details className="mc-disclosure rounded-sm border border-border-subtle bg-surface-subtle">
            <summary className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-medium text-ink-secondary hover:text-ink-primary">
              <ChevronRight size={14} className="mc-chevron shrink-0 text-ink-muted" aria-hidden="true" />
              <Plus size={14} className="shrink-0" aria-hidden="true" />
              <span>{locale === "zh" ? "挂载产物" : "Attach"}</span>
            </summary>

            <div className="space-y-2.5 border-t border-border-subtle bg-surface p-2.5">
              <SegmentedControl
                ariaLabel="Attachment mode"
                value={attachMode}
                onChange={setAttachMode}
                fullWidth
                size="xs"
                options={[
                  { value: "file", label: locale === "zh" ? "文件" : "File" },
                  { value: "code", label: locale === "zh" ? "源码" : "Code" },
                  { value: "repo", label: locale === "zh" ? "仓库/链接" : "Repo" },
                ]}
              />

              {attachMode === "file" ? (
                <label className="flex h-14 w-full cursor-pointer items-center justify-center gap-1.5 rounded-sm border border-dashed border-border-default bg-surface-subtle text-xs text-ink-secondary transition-colors hover:border-border-strong hover:text-ink-primary">
                  <Upload size={13} aria-hidden="true" />
                  <span>{locale === "zh" ? "上传或直接拖入画布" : "Upload file"}</span>
                  <input
                    type="file"
                    accept="image/*,.svg,.html,.htm,.md,.txt,.pdf,.json,.yaml,.yml,.csv"
                    className="hidden"
                    onChange={async (e) => {
                      const file = e.target.files?.[0];
                      if (!file) return;
                      const uploaded = await uploadWorkspaceArtifact(file);
                      if (uploaded) {
                        await attachNodeArtifact(selectedNode.id, {
                          type: uploaded.type,
                          title: uploaded.title,
                          uri: uploaded.uri,
                          mime_type: uploaded.mime_type,
                          sha256: uploaded.sha256,
                        });
                      }
                      e.target.value = "";
                    }}
                  />
                </label>
              ) : (
                <div className="space-y-2">
                  <Input
                    fieldSize="xs"
                    value={newAttTitle}
                    onChange={(e) => setNewAttTitle(e.target.value)}
                    placeholder={
                      attachMode === "code" ? "PlaybackController.ts" : "androidx/media3"
                    }
                  />
                  <Input
                    fieldSize="sm"
                    value={newAttUri}
                    onChange={(e) => setNewAttUri(e.target.value)}
                    placeholder={
                      attachMode === "code"
                        ? locale === "zh"
                          ? "本地源码路径"
                          : "/path/to/file.ts"
                        : "https://github.com/owner/repo"
                    }
                    className="font-mono"
                  />
                  {attachMode === "code" && (
                    <div className="grid grid-cols-2 gap-1.5">
                      <Input
                        fieldSize="sm"
                        type="number"
                        min={1}
                        value={newLineStart}
                        onChange={(e) => setNewLineStart(e.target.value)}
                        placeholder={locale === "zh" ? "起始行" : "Start"}
                        className="font-mono"
                      />
                      <Input
                        fieldSize="sm"
                        type="number"
                        min={1}
                        value={newLineEnd}
                        onChange={(e) => setNewLineEnd(e.target.value)}
                        placeholder={locale === "zh" ? "结束行" : "End"}
                        className="font-mono"
                      />
                    </div>
                  )}
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={mounting || !newAttUri.trim()}
                    onClick={() => void handleMountManualAttachment()}
                    className="w-full"
                  >
                    {locale === "zh" ? "挂载" : "Mount"}
                  </Button>
                </div>
              )}
            </div>
          </details>
          )}
  </>);
}
