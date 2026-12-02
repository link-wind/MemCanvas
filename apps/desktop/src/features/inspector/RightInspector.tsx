import {
  AlertTriangle,
  BookText,
  Bot,
  Cpu,
  Download,
  Layers,
  Maximize2,
  Plus,
  Search,
  Send,
  Upload,
} from "lucide-react";
import { useEffect, useState } from "react";

import type {
  AgentRunResult,
  CanvasDetailResponse,
  CompiledContext,
  CorpusSearchHit,
  DiscoveredModel,
  DocumentModel,
  NodeKind,
  ResolvedSourceRef,
} from "../../api/types";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

export type InspectorTab = "inspector" | "compiler" | "agent" | "corpus";

interface RightInspectorProps {
  detail: CanvasDetailResponse;
  locale: Locale;
  activeTab: InspectorTab;
  onChangeTab: (tab: InspectorTab) => void;
  selectedNodeId: string | null;
  compiled: CompiledContext | null;
  models: DiscoveredModel[];
  documents: DocumentModel[];
  resolvedSource: ResolvedSourceRef | null;
  agentRunning: boolean;
  agentResult: AgentRunResult | null;
  onAddNode: (payload: {
    kind: NodeKind;
    title: string;
    content: string;
    source_ref?: string;
  }) => Promise<void>;
  onUpdateNode: (payload: {
    node_id: string;
    kind: NodeKind;
    title: string;
    content: string;
    source_ref?: string | null;
  }) => Promise<void>;
  onCompile: (query: string, budget: number) => Promise<void>;
  onExpandCapsule: (capsuleId: string, query?: string) => void;
  onRunAgent: (prompt: string, model: string, budget: number) => Promise<void>;
  onUploadFile: (file: File) => Promise<void>;
  onFetchArxiv: (arxivId: string) => Promise<void>;
  onSearchCorpus: (query: string) => Promise<CorpusSearchHit[]>;
}

export function RightInspector({
  detail,
  locale,
  activeTab,
  onChangeTab,
  selectedNodeId,
  compiled,
  models,
  documents,
  resolvedSource,
  agentRunning,
  agentResult,
  onAddNode,
  onUpdateNode,
  onCompile,
  onExpandCapsule,
  onRunAgent,
  onUploadFile,
  onFetchArxiv,
  onSearchCorpus,
}: RightInspectorProps) {
  const t = TRANSLATIONS[locale];

  const [query, setQuery] = useState<string>(TRANSLATIONS.zh.defaultQuery);
  const [budget, setBudget] = useState(400);

  const [newKind, setNewKind] = useState<NodeKind>("evidence");
  const [newTitle, setNewTitle] = useState("");
  const [newContent, setNewContent] = useState("");
  const [newSource, setNewSource] = useState("");

  const [agentModel, setAgentModel] = useState("workbuddy/deepseek-v4.1-flash");
  const [agentPrompt, setAgentPrompt] = useState<string>(TRANSLATIONS.zh.defaultAgentPrompt);

  // Corpus / Provenance state
  const [arxivId, setArxivId] = useState("");
  const [fetchingArxiv, setFetchingArxiv] = useState(false);
  const [corpusQuery, setCorpusQuery] = useState("");
  const [corpusHits, setCorpusHits] = useState<CorpusSearchHit[]>([]);

  const selectedNode = detail.nodes.find((n) => n.id === selectedNodeId) || null;
  const selectedCapId =
    selectedNode && typeof selectedNode.metadata.capsule_id === "string"
      ? selectedNode.metadata.capsule_id
      : null;
  const selectedCapsule = selectedCapId ? detail.imported_capsules[selectedCapId] : null;

  const [editTitle, setEditTitle] = useState("");
  const [editContent, setEditContent] = useState("");

  useEffect(() => {
    if (selectedNode) {
      setEditTitle(selectedNode.title);
      setEditContent(selectedNode.content);
    }
  }, [selectedNode]);

  const budgetPct = compiled
    ? Math.min(
        100,
        Math.round((compiled.estimated_tokens / Math.max(1, compiled.token_budget)) * 100)
      )
    : 0;

  return (
    <aside className="mc-right-panel">
      <div className="mc-tab-bar">
        <button
          type="button"
          className={`mc-tab ${activeTab === "inspector" ? "is-active" : ""}`}
          onClick={() => onChangeTab("inspector")}
        >
          <Layers size={13} />
          {t.tabInspector}
        </button>
        <button
          type="button"
          className={`mc-tab ${activeTab === "compiler" ? "is-active" : ""}`}
          onClick={() => onChangeTab("compiler")}
        >
          <Cpu size={13} />
          {t.tabCompiler}
        </button>
        <button
          type="button"
          className={`mc-tab ${activeTab === "corpus" ? "is-active" : ""}`}
          onClick={() => onChangeTab("corpus")}
        >
          <BookText size={13} />
          {t.tabCorpus}
        </button>
        <button
          type="button"
          className={`mc-tab ${activeTab === "agent" ? "is-active" : ""}`}
          onClick={() => onChangeTab("agent")}
        >
          <Bot size={13} />
          {t.tabAgent}
        </button>
      </div>

      <div className="mc-panel-body">
        {activeTab === "inspector" && (
          <div className="mc-stack">
            {selectedNode ? (
              <div className="mc-card">
                <div className="mc-section-label">
                  {t.selectedNode} · <code>{selectedNode.id}</code>
                </div>
                <label className="mc-label">{t.fieldTitle}</label>
                <input
                  className="mc-input"
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                />
                <label className="mc-label">{t.fieldContent}</label>
                <textarea
                  className="mc-textarea"
                  rows={5}
                  value={editContent}
                  onChange={(e) => setEditContent(e.target.value)}
                />
                <button
                  type="button"
                  className="mc-btn-primary"
                  onClick={() =>
                    void onUpdateNode({
                      node_id: selectedNode.id,
                      kind: selectedNode.kind,
                      title: editTitle,
                      content: editContent,
                      source_ref: selectedNode.source_ref,
                    })
                  }
                >
                  {t.saveRevision(detail.canvas.working_rev)}
                </button>

                {selectedCapsule && (
                  <div className="mc-subbox">
                    <div className="mc-section-label">
                      {t.capsuleContract} · {selectedCapsule.source_canvas_id}@v
                      {selectedCapsule.source_version}
                    </div>
                    <p className="mc-small-text">{selectedCapsule.contract.purpose}</p>
                    {selectedCapsule.lint_warnings.length > 0 && (
                      <div className="mc-warning-box">
                        <div className="mc-warning-title">
                          <AlertTriangle size={12} />{" "}
                          {t.lintWarnings(selectedCapsule.lint_warnings.length)}
                        </div>
                        {selectedCapsule.lint_warnings.map((w, i) => (
                          <div key={i} className="mc-warning-item">
                            <strong>{w.code}</strong>: {w.message}
                          </div>
                        ))}
                      </div>
                    )}
                    <button
                      type="button"
                      className="mc-btn-secondary"
                      onClick={() => onExpandCapsule(selectedCapsule.id, query)}
                    >
                      <Maximize2 size={12} /> {t.expandSource}
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <div className="mc-empty-note">{t.emptySelectNote}</div>
            )}

            <div className="mc-card">
              <div className="mc-section-label">{t.addSemanticNode}</div>
              <select
                className="mc-input"
                value={newKind}
                onChange={(e) => setNewKind(e.target.value as NodeKind)}
              >
                <option value="evidence">{t.nodeKinds.evidence} (evidence)</option>
                <option value="claim">{t.nodeKinds.claim} (claim)</option>
                <option value="decision">{t.nodeKinds.decision} (decision)</option>
                <option value="question">{t.nodeKinds.question} (question)</option>
              </select>
              <input
                className="mc-input"
                placeholder={t.nodeTitlePlaceholder}
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
              />
              <input
                className="mc-input"
                placeholder={t.sourceRefPlaceholder}
                value={newSource}
                onChange={(e) => setNewSource(e.target.value)}
              />
              <textarea
                className="mc-textarea"
                rows={3}
                placeholder={t.nodeContentPlaceholder}
                value={newContent}
                onChange={(e) => setNewContent(e.target.value)}
              />
              <button
                type="button"
                className="mc-btn-primary"
                disabled={!newTitle.trim()}
                onClick={async () => {
                  await onAddNode({
                    kind: newKind,
                    title: newTitle.trim(),
                    content: newContent.trim(),
                    source_ref: newSource.trim() || undefined,
                  });
                  setNewTitle("");
                  setNewContent("");
                  setNewSource("");
                }}
              >
                <Plus size={13} /> {t.addNodeBtn}
              </button>
            </div>
          </div>
        )}

        {activeTab === "compiler" && (
          <div className="mc-stack">
            <div className="mc-card">
              <div className="mc-section-label">{t.compilerLens}</div>
              <label className="mc-label">{t.taskQuery}</label>
              <textarea
                className="mc-textarea"
                rows={2}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <label className="mc-label">
                {t.tokenBudget}：<strong>{budget}</strong>
              </label>
              <input
                type="range"
                min={150}
                max={2000}
                step={50}
                value={budget}
                onChange={(e) => setBudget(Number(e.target.value))}
                className="mc-slider"
              />
              <button
                type="button"
                className="mc-btn-primary"
                onClick={() => void onCompile(query, budget)}
              >
                {t.compileBtn}
              </button>
            </div>

            {compiled && (
              <>
                <div className="mc-card">
                  <div className="mc-budget-row">
                    <span>{t.budgetUsage}</span>
                    <strong>
                      {compiled.estimated_tokens} / {compiled.token_budget} tok ({budgetPct}%)
                    </strong>
                  </div>
                  <div className="mc-progress-track">
                    <div className="mc-progress-fill" style={{ width: `${budgetPct}%` }} />
                  </div>
                  <div className="mc-stat-row">
                    <span>{t.includedCount(compiled.included_refs.length)}</span>
                    <span>{t.omittedCount(compiled.omitted_refs.length)}</span>
                    <span>{t.hintsCount(compiled.expansion_hints.length)}</span>
                  </div>
                  {compiled.warnings.map((w, i) => (
                    <div key={i} className="mc-warning-item">
                      {w}
                    </div>
                  ))}
                </div>

                {compiled.expansion_hints.length > 0 && (
                  <div className="mc-card">
                    <div className="mc-section-label">{t.expansionHintsTitle}</div>
                    {compiled.expansion_hints.map((h) => (
                      <div key={h.capsule_id} className="mc-hint-item">
                        <div className="mc-hint-head">
                          <code>{h.capsule_node_id}</code>
                          <button
                            type="button"
                            className="mc-expand-btn"
                            onClick={() => onExpandCapsule(h.capsule_id, query)}
                          >
                            {t.expandBtn}
                          </button>
                        </div>
                        <div className="mc-small-text">{h.reason}</div>
                      </div>
                    ))}
                  </div>
                )}

                <div className="mc-card">
                  <div className="mc-section-label">{t.compiledPreview}</div>
                  <pre className="mc-code-preview">{compiled.text}</pre>
                </div>
              </>
            )}
          </div>
        )}

        {activeTab === "corpus" && (
          <div className="mc-stack">
            <div className="mc-card">
              <div className="mc-section-label">{t.provenanceTitle}</div>
              {resolvedSource ? (
                <div className="mc-stack">
                  <div>
                    <div className="mc-list-title">{resolvedSource.document.title}</div>
                    <div className="mc-muted">
                      {resolvedSource.document.id}
                      {resolvedSource.document.authors.length > 0
                        ? ` · ${resolvedSource.document.authors.join(", ")}`
                        : ""}
                    </div>
                  </div>
                  {resolvedSource.context_chunks.map((ch) => {
                    const isTarget = ch.chunk_id === resolvedSource.target_chunk.chunk_id;
                    return (
                      <div
                        key={ch.chunk_id}
                        className={isTarget ? "mc-chunk-highlight" : "mc-chunk-normal"}
                      >
                        <div className="mc-hint-head">
                          <code>
                            {ch.doc_id}#{ch.chunk_id}
                          </code>
                          <span className="mc-muted">
                            p.{ch.page_no} · {ch.section}
                          </span>
                        </div>
                        <p className="mc-small-text" style={{ marginTop: 4 }}>
                          {ch.text}
                        </p>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="mc-small-text">{t.provenanceHint}</div>
              )}
            </div>

            <div className="mc-card">
              <div className="mc-section-label">{t.corpusImportTitle}</div>
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  className="mc-input"
                  placeholder={t.arxivPlaceholder}
                  value={arxivId}
                  onChange={(e) => setArxivId(e.target.value)}
                />
                <button
                  type="button"
                  className="mc-btn-primary"
                  style={{ flexShrink: 0 }}
                  disabled={fetchingArxiv || !arxivId.trim()}
                  onClick={async () => {
                    setFetchingArxiv(true);
                    try {
                      await onFetchArxiv(arxivId.trim());
                      setArxivId("");
                    } finally {
                      setFetchingArxiv(false);
                    }
                  }}
                >
                  <Download size={12} />
                  {fetchingArxiv ? t.fetchingArxivBtn : t.fetchArxivBtn}
                </button>
              </div>
              <label className="mc-btn-secondary" style={{ justifyContent: "center" }}>
                <Upload size={13} />
                {t.uploadPdfBtn}
                <input
                  type="file"
                  accept=".pdf,.md,.txt"
                  style={{ display: "none" }}
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) {
                      void onUploadFile(f);
                      e.target.value = "";
                    }
                  }}
                />
              </label>
            </div>

            <div className="mc-card">
              <div className="mc-section-label">{t.corpusSearchTitle}</div>
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  className="mc-input"
                  placeholder={t.corpusSearchPlaceholder}
                  value={corpusQuery}
                  onChange={(e) => setCorpusQuery(e.target.value)}
                />
                <button
                  type="button"
                  className="mc-btn-secondary"
                  disabled={!corpusQuery.trim()}
                  onClick={async () => {
                    const hits = await onSearchCorpus(corpusQuery.trim());
                    setCorpusHits(hits);
                  }}
                >
                  <Search size={12} />
                  {t.searchBtn}
                </button>
              </div>
              {corpusHits.map((h) => (
                <div key={h.source_ref} className="mc-hint-item">
                  <div className="mc-hint-head">
                    <code>{h.source_ref}</code>
                    <button
                      type="button"
                      className="mc-mini-btn"
                      onClick={() =>
                        void onAddNode({
                          kind: "evidence",
                          title: `${h.document.title.slice(0, 42)} (${h.chunk.section})`,
                          content: h.chunk.text.slice(0, 320),
                          source_ref: h.source_ref,
                        })
                      }
                    >
                      {t.citeToCanvasBtn}
                    </button>
                  </div>
                  <div className="mc-small-text" style={{ marginTop: 4 }}>
                    {h.chunk.text.slice(0, 180)}
                    {h.chunk.text.length > 180 ? "..." : ""}
                  </div>
                </div>
              ))}
            </div>

            <div className="mc-card">
              <div className="mc-section-label">{t.ingestedDocs(documents.length)}</div>
              {documents.map((d) => (
                <div key={d.id} className="mc-trace-step">
                  <div className="mc-list-title">{d.title}</div>
                  <div className="mc-muted">
                    {d.id} · {d.source_type} · {d.page_count} 页
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {activeTab === "agent" && (
          <div className="mc-stack">
            <div className="mc-card">
              <div className="mc-section-label">{t.agentTitle}</div>
              <label className="mc-label">{t.modelLabel}</label>
              <select
                className="mc-input"
                value={agentModel}
                onChange={(e) => setAgentModel(e.target.value)}
              >
                <option value="workbuddy/deepseek-v4.1-flash">
                  workbuddy/deepseek-v4.1-flash（DeepSeek-V4.1-Flash）
                </option>
                <option value="deepseek/deepseek-v4-pro">
                  deepseek/deepseek-v4-pro（DeepSeek-V4-Pro）
                </option>
                {models
                  .filter(
                    (m) =>
                      m.id !== "workbuddy/deepseek-v4.1-flash" &&
                      m.id !== "deepseek/deepseek-v4-pro"
                  )
                  .slice(0, 15)
                  .map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.id}
                    </option>
                  ))}
              </select>
              <label className="mc-label">{t.instructionLabel}</label>
              <textarea
                className="mc-textarea"
                rows={4}
                value={agentPrompt}
                onChange={(e) => setAgentPrompt(e.target.value)}
              />
              <button
                type="button"
                className="mc-btn-primary"
                disabled={agentRunning || !agentPrompt.trim()}
                onClick={() => void onRunAgent(agentPrompt, agentModel, budget)}
              >
                <Send size={13} />
                {agentRunning ? t.runningAgentBtn : t.runAgentBtn}
              </button>
            </div>

            {agentResult && (
              <div className="mc-card">
                <div className="mc-section-label">
                  {t.runSummary(
                    agentResult.steps_taken,
                    agentResult.cost.estimated_cost_usd.toFixed(5)
                  )}
                </div>
                <div className="mc-stat-row">
                  <span>{t.tokensIn(agentResult.cost.prompt_tokens)}</span>
                  <span>{t.tokensOut(agentResult.cost.completion_tokens)}</span>
                  <span>{t.toolsCount(agentResult.cost.tool_calls)}</span>
                </div>
                {agentResult.traces.map((st) => (
                  <div key={st.step} className="mc-trace-step">
                    <strong>
                      {t.stepLabel(st.step, st.compiled_tokens, st.expansion_hint_count)}
                    </strong>
                    {st.tool_calls.map((tc, idx) => (
                      <div key={idx} className="mc-trace-call">
                        <code>{tc.name}</code> {tc.ok ? "✓" : "✗"} ({tc.token_cost} tok)
                      </div>
                    ))}
                  </div>
                ))}
                <div className="mc-section-label" style={{ marginTop: 10 }}>
                  {t.finalResponse}
                </div>
                <pre className="mc-code-preview">{agentResult.final_answer}</pre>
              </div>
            )}
          </div>
        )}
      </div>
    </aside>
  );
}
