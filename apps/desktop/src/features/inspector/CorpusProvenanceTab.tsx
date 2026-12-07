import { FileText, Plus, Search, Upload } from "lucide-react";
import { useRef, useState } from "react";

import type { AttachmentModel, CorpusSearchHit, DocumentModel, WorkspaceArtifactItem, WorkspaceTreeCanvas } from "../../api/types";
import { Button, Dialog, IconButton, Input } from "../../components/ui";
import { openExternalUrl, openProjectPdf } from "../../platform/bridge";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { SafeHtmlFrame } from "./SafeHtmlFrame";

type AssetPreview = { title: string; text: string } | { title: string; uri: string; type: "image" | "html" };

export function CorpusProvenanceTab() {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const client = useWorkspaceStore((s) => s.client);
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir ?? "");
  const artifacts = useWorkspaceStore((s) => s.artifacts);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const setRightSidebarOpen = useWorkspaceStore((s) => s.setRightSidebarOpen);
  const detail = useCanvasStore((s) => s.detail);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const upsertNode = useCanvasStore((s) => s.upsertNode);
  const attachNodeArtifact = useCanvasStore((s) => s.attachNodeArtifact);
  const resolvedSource = useInspectorStore((s) => s.resolvedSource);
  const resolveSourceRef = useInspectorStore((s) => s.resolveSourceRef);
  const uploadWorkspaceArtifact = useInspectorStore((s) => s.uploadWorkspaceArtifact);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState<{ query: string; canvases: WorkspaceTreeCanvas[]; hits: CorpusSearchHit[] }>();
  const [searching, setSearching] = useState(false);
  const [preview, setPreview] = useState<AssetPreview>();
  const [uploading, setUploading] = useState(false);
  const searchRequest = useRef(0);
  const t = (cn: string, en: string) => zh ? cn : en;
  const row = "flex min-w-0 flex-1 items-center gap-2 rounded-sm px-2 py-1.5 text-left text-xs text-ink-primary hover:bg-surface-muted cursor-pointer";
  const report = (err: unknown) => pushToast(err instanceof Error ? err.message : String(err), "error");
  const sameWorkspace = () => useWorkspaceStore.getState().workspace?.workspace_dir === workspaceDir;

  const submitSearch = async () => {
    const value = query.trim();
    if (!client || !value) return;
    const request = ++searchRequest.current;
    setSearching(true);
    const [tree, corpus] = await Promise.allSettled([client.getWorkspaceTree(), client.searchCorpus(value)]);
    if (request !== searchRequest.current || !sameWorkspace()) return;
    setSearching(false);
    const canvases = tree.status === "fulfilled" && tree.value.workspace.workspace_dir === workspaceDir
      ? tree.value.canvases : [];
    setSearch({ query: value, canvases, hits: corpus.status === "fulfilled" ? corpus.value.hits : [] });
    for (const outcome of [tree, corpus]) {
      if (outcome.status === "rejected") report(outcome.reason);
    }
  };

  const resolvedHit = resolvedSource && search?.hits.find((hit) =>
    hit.document.id === resolvedSource.document.id && hit.chunk.chunk_id === resolvedSource.target_chunk.chunk_id);
  const matches = (value: string) => !search || value.toLowerCase().includes(search.query.toLowerCase());
  const foundArtifacts = artifacts.filter((art) => matches(art.name));
  const foundNodes = search?.canvases.flatMap((canvas) => canvas.nodes
    .filter((node) => matches(node.title))
    .map((node) => ({ node, canvas }))) ?? [];
  const linkedAssets = (detail?.nodes ?? []).filter((node) => node.status !== "archived")
    .flatMap((node) => (node.attachments ?? []).filter((att) =>
      (att.type === "code_ref" && !att.uri.startsWith("artifacts/")) ||
      ((att.type === "url" || att.type === "repo" || att.type === "doc") && /^https?:\/\//i.test(att.uri))
    ).filter((att) => matches(`${att.title} ${att.uri}`)).map((att) => ({ node, att })));

  const attach = async (art: WorkspaceArtifactItem) => {
    const attachment = { type: art.type, title: art.name, uri: art.uri, mime_type: art.mime_type };
    const result = selectedNodeId ? await attachNodeArtifact(selectedNodeId, attachment) : await upsertNode({
      kind: "evidence", title: art.name, content: "",
      attachments: [{ ...attachment, id: crypto.randomUUID() }],
    });
    if (result) pushToast(art.name, "success");
  };

  const openArtifact = async (art: WorkspaceArtifactItem) => {
    if (!client) return;
    try {
      if (art.mime_type === "application/pdf" || /\.pdf$/i.test(art.uri)) {
        await openProjectPdf(workspaceDir, art.uri, () => client.fetchArtifactBlob(art.uri));
      } else if (art.type === "image" || art.type === "html") {
        setPreview({ title: art.name, uri: art.uri, type: art.type });
      } else {
        const body = await client.fetchArtifactText(art.uri);
        if (sameWorkspace()) setPreview({ title: art.name, text: body });
      }
    } catch (err) { report(err); }
  };

  const openLinkedAsset = async (att: AttachmentModel) => {
    if (!client) return;
    try {
      if (att.type === "code_ref") {
        const result = await client.previewCodeAttachment({
          uri: att.uri, line_start: att.line_start ?? undefined, line_end: att.line_end ?? undefined,
        });
        if (!result.exists) throw new Error(t("找不到源码文件", "Source file not found"));
        if (sameWorkspace()) setPreview({ title: att.title, text: result.content });
      } else {
        await openExternalUrl(att.uri);
      }
    } catch (err) { report(err); }
  };

  const openSource = async (document: DocumentModel) => {
    if (!client) return;
    try {
      if (/^https?:\/\//i.test(document.source_uri)) {
        await openExternalUrl(document.source_uri);
      } else if (/\.pdf$/i.test(document.file_path)) {
        await openProjectPdf(workspaceDir, document.file_path, () => client.fetchCorpusDocument(document.id));
      }
    } catch (err) { report(err); }
  };

  return (
    <div className="flex-1 space-y-3 overflow-y-auto p-3">
      <form className="flex items-center gap-1" onSubmit={(event) => { event.preventDefault(); void submitSearch(); }}>
        <Input aria-label={t("搜索项目", "Search project")} placeholder={t("搜索节点和资料", "Search nodes and assets")}
          value={query} onChange={(event) => {
            setQuery(event.target.value);
            searchRequest.current += 1;
            setSearching(false);
            setSearch(undefined);
          }} />
        <IconButton aria-label={t("搜索", "Search")} type="submit" size="sm" disabled={!client || !query.trim() || searching}>
          <Search size={14} aria-hidden="true" />
        </IconButton>
      </form>
      {searching && <p role="status" className="m-0 text-xs text-ink-secondary">{t("正在搜索…", "Searching…")}</p>}
      {search && !foundNodes.length && !foundArtifacts.length && !linkedAssets.length && !search.hits.length && (
        <p className="m-0 text-xs text-ink-secondary">{t("没有匹配结果", "No results found")}</p>
      )}

      {foundNodes.length > 0 && (
        <section>
          <h2 className="mb-1 px-2 text-xs font-semibold text-ink-secondary">{t("节点", "Nodes")}</h2>
          {foundNodes.map(({ node, canvas }) => (
            <button type="button" key={`${canvas.id}:${node.id}`} className={`${row} w-full`} onClick={async () => {
              if (useCanvasStore.getState().activeCanvasId !== canvas.id) await useCanvasStore.getState().selectCanvas(canvas.id);
              const state = useCanvasStore.getState();
              if (!sameWorkspace() || state.activeCanvasId !== canvas.id || state.detail?.canvas.id !== canvas.id) return;
              state.focusCanvasNode(node.id);
              useInspectorStore.getState().setRightPanelMode("auto");
              setRightSidebarOpen(true);
            }}>
              <span className="min-w-0">
                <span className="block truncate font-medium">{node.title}</span>
                <span className="block truncate text-ink-secondary">{canvas.title}</span>
              </span>
            </button>
          ))}
        </section>
      )}

      <section>
        <div className="mb-1 flex items-center justify-between gap-2 px-2">
          <h2 className="m-0 text-xs font-semibold text-ink-secondary">{t("项目资产", "Assets")}</h2>
          <label className="relative inline-flex cursor-pointer items-center gap-1 rounded-sm px-2 py-1 text-xs font-medium text-ink-primary hover:bg-surface-muted focus-within:ring-2 focus-within:ring-accent-link">
            <Upload size={13} aria-hidden="true" />
            {uploading ? t("上传中…", "Uploading…") : t("上传", "Upload")}
            <input type="file" className="sr-only" disabled={!client || uploading}
              accept="image/*,.svg,.html,.htm,.md,.txt,.pdf,.json,.yaml,.yml,.csv,.py,.ts,.tsx,.js"
              onChange={async (event) => {
                const file = event.currentTarget.files?.[0];
                event.currentTarget.value = "";
                if (!file) return;
                setUploading(true);
                try { await uploadWorkspaceArtifact(file); }
                finally { setUploading(false); }
              }} />
          </label>
        </div>
        {foundArtifacts.map((art) => (
          <div key={art.uri} className="flex items-center">
            <button type="button" className={row} onClick={() => void openArtifact(art)}>
              <FileText size={13} className="shrink-0 text-ink-secondary" aria-hidden="true" />
              <span className="truncate">{art.name}</span>
            </button>
            {activeCanvasId && (
              <IconButton size="sm" aria-label={selectedNodeId ? t("挂载到选中节点", "Attach to selected node") : t("加入画布", "Add to canvas")}
                onClick={() => void attach(art)}>
                <Plus size={13} aria-hidden="true" />
              </IconButton>
            )}
          </div>
        ))}
        {linkedAssets.map(({ node, att }) => (
          <button type="button" key={`${node.id}:${att.id}`} className={`${row} w-full`} onClick={() => void openLinkedAsset(att)}>
            <span className="min-w-0">
              <span className="block truncate">{att.title}</span>
              <span className="block truncate text-ink-secondary">{node.title}</span>
            </span>
          </button>
        ))}
      </section>

      {resolvedSource && (
        <section className="space-y-2 border-t border-border-subtle px-2 pt-3">
          <h2 className="m-0 break-words text-xs font-semibold text-ink-primary">{resolvedSource.document.title}</h2>
          <p className="m-0 whitespace-pre-wrap text-xs leading-relaxed text-ink-secondary">{resolvedSource.target_chunk.text}</p>
          <div className="flex flex-wrap gap-2">
            {(/^https?:\/\//i.test(resolvedSource.document.source_uri) || /\.pdf$/i.test(resolvedSource.document.file_path)) && (
              <Button size="sm" onClick={() => void openSource(resolvedSource.document)}>{t("打开文档", "Open document")}</Button>
            )}
            {activeCanvasId && resolvedHit && (
              <Button size="sm" onClick={() => void upsertNode({
                kind: "evidence",
                title: resolvedHit.document.title,
                content: resolvedHit.chunk.text.slice(0, 320),
                source_ref: resolvedHit.source_ref,
              })}>{t("加入画布作为证据", "Add evidence")}</Button>
            )}
          </div>
        </section>
      )}

      {Boolean(search?.hits.length) && (
        <section className="space-y-2 border-t border-border-subtle pt-3">
          <h2 className="m-0 px-2 text-xs font-semibold text-ink-secondary">{t("文档匹配", "Document matches")}</h2>
          {search?.hits.map((hit) => (
            <button key={hit.source_ref} type="button" className={`${row} w-full`} onClick={() => void resolveSourceRef(hit.source_ref)}>
              <span className="min-w-0">
                <span className="block truncate font-medium">{hit.document.title}</span>
                <span className="line-clamp-2 text-ink-secondary">{hit.chunk.text}</span>
              </span>
            </button>
          ))}
        </section>
      )}

      <Dialog open={Boolean(preview)} onClose={() => setPreview(undefined)} title={preview?.title ?? ""}>
        {preview && client && ("text" in preview ? (
          <pre className="m-0 overflow-auto whitespace-pre-wrap break-words p-4 text-xs text-ink-primary">{preview.text}</pre>
        ) : preview.type === "image" ? (
          <img src={client.artifactRawUrl(preview.uri)} alt={preview.title} className="max-h-[65vh] w-full object-contain" />
        ) : (
          <SafeHtmlFrame client={client} uri={preview.uri} title={preview.title} className="h-[60vh] w-full" />
        ))}
      </Dialog>
    </div>
  );
}
