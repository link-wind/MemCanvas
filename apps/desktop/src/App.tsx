import {
  Box,
  FolderOpen,
  Languages,
  PackagePlus,
  Plus,
  RefreshCw,
  Sparkles,
  Wifi,
  WifiOff,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { MemCanvasApiClient } from "./api/client";
import type {
  AgentRunResult,
  CanvasDetailResponse,
  CanvasModel,
  CapsuleModel,
  CompiledContext,
  DiscoveredModel,
  DocumentModel,
  ResolvedSourceRef,
  WorkspaceInfo,
} from "./api/types";
import { CanvasBoard } from "./features/canvas/CanvasBoard";
import { RightInspector, type InspectorTab } from "./features/inspector/RightInspector";
import { TRANSLATIONS, type Locale } from "./i18n/translations";
import { getServerConnection, pickWorkspaceFolder } from "./platform/bridge";

export function App() {
  const [locale, setLocale] = useState<Locale>("zh");
  const t = TRANSLATIONS[locale];

  const [client, setClient] = useState<MemCanvasApiClient | null>(null);
  const [runtimeMode, setRuntimeMode] = useState<"tauri" | "web">("web");
  const [wsConnected, setWsConnected] = useState(false);
  const [workspace, setWorkspace] = useState<WorkspaceInfo | null>(null);
  const [canvases, setCanvases] = useState<CanvasModel[]>([]);
  const [capsules, setCapsules] = useState<CapsuleModel[]>([]);
  const [documents, setDocuments] = useState<DocumentModel[]>([]);
  const [resolvedSource, setResolvedSource] = useState<ResolvedSourceRef | null>(null);
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>("compiler");
  const [models, setModels] = useState<DiscoveredModel[]>([]);
  const [activeCanvasId, setActiveCanvasId] = useState<string | null>(null);
  const [detail, setDetail] = useState<CanvasDetailResponse | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [compiled, setCompiled] = useState<CompiledContext | null>(null);
  const [expandedResult, setExpandedResult] = useState<
    Awaited<ReturnType<MemCanvasApiClient["expandCapsule"]>> | null
  >(null);
  const [highlightedNodeIds, setHighlightedNodeIds] = useState<Set<string>>(new Set());
  const [agentRunning, setAgentRunning] = useState(false);
  const [agentResult, setAgentResult] = useState<AgentRunResult | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const refreshAll = useCallback(
    async (api: MemCanvasApiClient, preferredCanvasId?: string | null) => {
      const [wsInfo, cvsList, capList, docList] = await Promise.all([
        api.getWorkspace(),
        api.listCanvases(),
        api.listCapsules(),
        api.listDocuments(),
      ]);
      setWorkspace(wsInfo);
      setCanvases(cvsList);
      setCapsules(capList);
      setDocuments(docList);

      const targetId =
        preferredCanvasId && cvsList.some((c) => c.id === preferredCanvasId)
          ? preferredCanvasId
          : cvsList.find((c) => c.id === "comp_retrieval_proposal")?.id || cvsList[0]?.id || null;

      setActiveCanvasId(targetId);
      if (targetId) {
        const det = await api.getCanvasDetail(targetId);
        setDetail(det);
      } else {
        setDetail(null);
      }
    },
    []
  );

  useEffect(() => {
    let cleanupWs: (() => void) | undefined;
    const init = async () => {
      try {
        const conn = await getServerConnection();
        setRuntimeMode(conn.mode);
        const api = new MemCanvasApiClient(conn);
        setClient(api);
        await refreshAll(api);
        api
          .listModels("magpie")
          .then((res) => setModels(res.models))
          .catch(() => {});

        cleanupWs = api.connectEvents(
          (ev) => {
            if (
              ev.event_type === "canvas.node_upserted" ||
              ev.event_type === "canvas.edge_linked" ||
              ev.event_type === "capsule.packed" ||
              ev.event_type === "capsule.imported"
            ) {
              setActiveCanvasId((curr) => {
                void refreshAll(api, curr);
                return curr;
              });
            }
          },
          (ok) => setWsConnected(ok)
        );
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        setErrorBanner(TRANSLATIONS.zh.connectError(msg));
      }
    };
    void init();
    return () => {
      cleanupWs?.();
    };
  }, [refreshAll]);

  const selectCanvas = async (canvasId: string) => {
    if (!client) return;
    setActiveCanvasId(canvasId);
    setSelectedNodeId(null);
    setExpandedResult(null);
    setCompiled(null);
    setHighlightedNodeIds(new Set());
    try {
      const det = await client.getCanvasDetail(canvasId);
      setDetail(det);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleExpandCapsule = useCallback(
    async (capsuleId: string, query?: string) => {
      if (!client || !activeCanvasId) return;
      try {
        setErrorBanner(null);
        const res = await client.expandCapsule(capsuleId, {
          query: query || "",
          via_canvas_id: activeCanvasId,
          token_budget: 1200,
          max_depth: 2,
        });
        setExpandedResult(res);
      } catch (err) {
        setErrorBanner(err instanceof Error ? err.message : String(err));
      }
    },
    [client, activeCanvasId]
  );

  const handleOpenSourceRef = useCallback(
    async (sourceRef: string) => {
      if (!client) return;
      try {
        setErrorBanner(null);
        const resolved = await client.resolveSourceRef(sourceRef);
        setResolvedSource(resolved);
        setInspectorTab("corpus");
      } catch (err) {
        setErrorBanner(err instanceof Error ? err.message : String(err));
      }
    },
    [client]
  );

  const handlePackCurrentCanvas = async () => {
    if (!client || !detail) return;
    const purpose = window.prompt(t.promptPackPurpose(detail.canvas.title));
    if (!purpose || !purpose.trim()) return;
    try {
      setErrorBanner(null);
      const exported = detail.nodes
        .filter((n) => n.kind === "claim" || n.kind === "decision")
        .slice(0, 3)
        .map((n) => n.id);
      await client.packCanvas(detail.canvas.id, detail.canvas.working_rev, {
        purpose: purpose.trim(),
        key_claims: [],
        caveats_and_assumptions: [],
        open_questions: [],
        exported_node_ids: exported,
      });
      await refreshAll(client, detail.canvas.id);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleImportCapsule = async (capsuleId: string) => {
    if (!client || !detail) return;
    try {
      setErrorBanner(null);
      await client.importCapsule(detail.canvas.id, detail.canvas.working_rev, capsuleId);
      await refreshAll(client, detail.canvas.id);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleOpenFolder = async () => {
    if (!client) return;
    const folder = await pickWorkspaceFolder();
    if (!folder) return;
    try {
      setErrorBanner(null);
      await client.openWorkspace(folder);
      await refreshAll(client);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="mc-shell">
      <header className="mc-topbar">
        <div className="mc-brand">
          <Box size={16} className="mc-brand-icon" />
          <strong>MemCanvas</strong>
          <span className="mc-pill">{runtimeMode === "tauri" ? t.modeTauri : t.modeWeb}</span>
          {workspace && <span className="mc-muted">{workspace.workspace_dir}</span>}
        </div>
        <div className="mc-topbar-actions">
          <button type="button" className="mc-btn-secondary" onClick={handleOpenFolder}>
            <FolderOpen size={13} /> {t.openWorkspace}
          </button>
          <button
            type="button"
            className="mc-btn-secondary"
            onClick={async () => {
              if (!client) return;
              const res = await client.seedDemo();
              await refreshAll(client, res.default_canvas_id);
            }}
          >
            <Sparkles size={13} /> {t.loadDemo}
          </button>
          <button
            type="button"
            className="mc-btn-secondary"
            title="切换语言 / Switch Language"
            onClick={() => setLocale((prev) => (prev === "zh" ? "en" : "zh"))}
          >
            <Languages size={13} /> {locale === "zh" ? "中文" : "EN"}
          </button>
          <button
            type="button"
            className="mc-btn-secondary"
            onClick={() => client && void refreshAll(client, activeCanvasId)}
          >
            <RefreshCw size={13} />
          </button>
          <span className={`mc-ws-dot ${wsConnected ? "is-up" : "is-down"}`}>
            {wsConnected ? <Wifi size={13} /> : <WifiOff size={13} />}
            {wsConnected ? t.wsLive : t.wsOffline}
          </span>
        </div>
      </header>

      {errorBanner && (
        <div className="mc-error-banner">
          <span>{errorBanner}</span>
          <button type="button" onClick={() => setErrorBanner(null)}>
            {t.dismiss}
          </button>
        </div>
      )}

      <div className="mc-main">
        <aside className="mc-left-sidebar">
          <div className="mc-sidebar-section">
            <div className="mc-sidebar-head">
              <span>
                {t.canvases}（{canvases.length}）
              </span>
              <button
                type="button"
                className="mc-icon-btn"
                title={t.newCanvas}
                onClick={async () => {
                  if (!client) return;
                  const title = window.prompt(t.promptNewCanvas);
                  if (!title?.trim()) return;
                  const created = await client.createCanvas(title.trim());
                  await refreshAll(client, created.id);
                }}
              >
                <Plus size={14} />
              </button>
            </div>
            <div className="mc-list">
              {canvases.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  className={`mc-list-item ${c.id === activeCanvasId ? "is-active" : ""}`}
                  onClick={() => void selectCanvas(c.id)}
                >
                  <div className="mc-list-title">{c.title}</div>
                  <div className="mc-list-sub">
                    {c.id} · v{c.latest_version}
                  </div>
                </button>
              ))}
            </div>
          </div>

          <div className="mc-sidebar-section">
            <div className="mc-sidebar-head">
              <span>
                {t.capsuleLibrary}（{capsules.length}）
              </span>
              <button
                type="button"
                className="mc-icon-btn"
                title={t.packCurrent}
                onClick={() => void handlePackCurrentCanvas()}
              >
                <PackagePlus size={14} />
              </button>
            </div>
            <div className="mc-list">
              {capsules.map((cap) => (
                <div key={cap.id} className="mc-capsule-lib-item">
                  <div className="mc-list-title">
                    {cap.source_canvas_id}@v{cap.source_version}
                  </div>
                  <div className="mc-list-sub">{cap.contract.purpose}</div>
                  <div className="mc-capsule-lib-actions">
                    <span className="mc-muted">
                      {t.caveatsMeta(cap.system_caveat_refs.length, cap.lint_warnings.length)}
                    </span>
                    <button
                      type="button"
                      className="mc-mini-btn"
                      disabled={!detail || detail.canvas.id === cap.source_canvas_id}
                      onClick={() => void handleImportCapsule(cap.id)}
                    >
                      {t.importBtn}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </aside>

        <main className="mc-center-stage">
          {detail ? (
            <CanvasBoard
              detail={detail}
              locale={locale}
              selectedNodeId={selectedNodeId}
              highlightedNodeIds={highlightedNodeIds}
              expandedResult={expandedResult}
              onSelectNode={setSelectedNodeId}
              onSavePositions={(items) => {
                if (client && detail) {
                  void client.saveViewStates(detail.canvas.id, items);
                }
              }}
              onExpandCapsule={(cid) => void handleExpandCapsule(cid)}
              onOpenSourceRef={(ref) => void handleOpenSourceRef(ref)}
              onCloseExpand={() => setExpandedResult(null)}
            />
          ) : (
            <div className="mc-empty-stage">
              <p>{t.emptyStage}</p>
            </div>
          )}
        </main>

        {detail && (
          <RightInspector
            detail={detail}
            locale={locale}
            activeTab={inspectorTab}
            onChangeTab={setInspectorTab}
            selectedNodeId={selectedNodeId}
            compiled={compiled}
            models={models}
            documents={documents}
            resolvedSource={resolvedSource}
            agentRunning={agentRunning}
            agentResult={agentResult}
            onAddNode={async (payload) => {
              if (!client) return;
              await client.upsertNode(detail.canvas.id, {
                expected_rev: detail.canvas.working_rev,
                ...payload,
              });
              await refreshAll(client, detail.canvas.id);
            }}
            onUpdateNode={async (payload) => {
              if (!client) return;
              await client.upsertNode(detail.canvas.id, {
                expected_rev: detail.canvas.working_rev,
                ...payload,
              });
              await refreshAll(client, detail.canvas.id);
            }}
            onCompile={async (q, b) => {
              if (!client) return;
              const res = await client.compileContext(detail.canvas.id, q, b);
              setCompiled(res);
              const includedIds = new Set(res.included_refs.map((r) => r.split(":")[1]));
              setHighlightedNodeIds(includedIds);
            }}
            onExpandCapsule={(cid, q) => void handleExpandCapsule(cid, q)}
            onUploadFile={async (file) => {
              if (!client) return;
              setErrorBanner(null);
              try {
                await client.uploadDocument(file);
                await refreshAll(client, detail.canvas.id);
              } catch (err) {
                setErrorBanner(err instanceof Error ? err.message : String(err));
              }
            }}
            onFetchArxiv={async (id) => {
              if (!client) return;
              setErrorBanner(null);
              try {
                await client.ingestArxiv(id);
                await refreshAll(client, detail.canvas.id);
              } catch (err) {
                setErrorBanner(err instanceof Error ? err.message : String(err));
              }
            }}
            onSearchCorpus={async (q) => {
              if (!client) return [];
              const res = await client.searchCorpus(q, 10);
              return res.hits;
            }}
            onRunAgent={async (prompt, model, workingBudget) => {
              if (!client) return;
              setAgentRunning(true);
              setErrorBanner(null);
              try {
                const res = await client.runAgent(detail.canvas.id, {
                  prompt,
                  model,
                  working_budget: workingBudget,
                });
                setAgentResult(res);
                await refreshAll(client, detail.canvas.id);
              } catch (err) {
                setErrorBanner(err instanceof Error ? err.message : String(err));
              } finally {
                setAgentRunning(false);
              }
            }}
          />
        )}
      </div>
    </div>
  );
}
