import { lazy, Suspense, useState, type ReactNode } from "react";
import { FileStack, ListTree, Maximize2, Network, PanelRight, Search, X } from "lucide-react";
import { CanvasUtilities } from "../../components/TopBar";
import { LeftSidebar } from "../../components/LeftSidebar";
import { ErrorBoundary } from "../../components/ErrorBoundary";
import { Hint } from "../../components/ui/ActionMenu";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { memoryKind } from "../memory/MemoryActions";

const Inspector = lazy(() => import("../inspector/RightInspector").then(m => ({ default: m.RightInspector })));
type Props = { zh: boolean };

export function CanvasTools({ zh }: Props) {
  const { canvasDirectoryOpen, canvasInspectorOpen, toggleLeftSidebar, toggleRightSidebar,
    memoryPanelOpen, setMemoryPanelOpen, setActivePage } = useWorkspaceStore();
  const title = useCanvasStore(s => s.detail?.canvas.title);
  const full = zh ? "完整编辑器" : "Full editor";
  return <>
    <button className="desk-link" aria-label={zh ? "画布目录" : "Canvas directory"}
      aria-expanded={canvasDirectoryOpen} onClick={toggleLeftSidebar}>
      <ListTree />{zh ? "目录" : "Index"}
    </button>
    <span className="desk-map-title" title={title}>{title}</span>
    <button className="desk-link" aria-pressed={memoryPanelOpen}
      aria-label={zh ? "项目解构与记忆" : "Project Memory"} onClick={() => setMemoryPanelOpen(!memoryPanelOpen)}>
      <Network />{zh ? "项目记忆" : "Memory"}
    </button>
    <button className="desk-link" aria-label={zh ? "节点详情" : "Node details"}
      aria-expanded={canvasInspectorOpen} onClick={() => {
        if (!canvasInspectorOpen) useInspectorStore.getState().setRightPanelMode("auto");
        toggleRightSidebar();
      }}>
      <PanelRight />{zh ? "详情" : "Details"}
    </button>
    <div className="desk-map-utilities"><CanvasUtilities embedded /></div>
    <Hint label={full}>
      <button className="desk-icon" aria-label={full} onClick={() => setActivePage("canvas")}><Maximize2 /></button>
    </Hint>
  </>;
}

function Outline({ zh }: Props) {
  const [query, setQuery] = useState("");
  const { detail, selectedNodeId, focusCanvasNode, replaySnapshot } = useCanvasStore();
  const nodes = detail?.nodes.filter(n => n.status === "active") ?? [];
  if (!nodes.length || replaySnapshot) return null;
  const matches = nodes.filter(n => (n.title + " " + memoryKind(n.kind, zh)).toLowerCase().includes(query.trim().toLowerCase()));
  const label = zh ? "查找节点" : "Find nodes";
  return <section className="desk-outline">
    <label className="desk-search"><Search />
      <input value={query} type="search" aria-label={label} placeholder={label} onChange={e => setQuery(e.target.value)} />
    </label>
    {!matches.length && <p className="desk-note">{zh ? "没有匹配的节点" : "No matching nodes"}</p>}
    {matches.map(n => <button className="desk-row" key={n.id} aria-pressed={selectedNodeId === n.id}
      onClick={() => {
        focusCanvasNode(n.id);
        useInspectorStore.getState().setRightPanelMode("auto");
        const desk = useWorkspaceStore.getState();
        if (desk.inspectOnSelect) desk.setRightSidebarOpen(true);
      }}>
      <small>{memoryKind(n.kind, zh)}</small><span title={n.title}>{n.title}</span>
    </button>)}
  </section>;
}

export function CanvasDirectory({ zh, children }: Props & { children: ReactNode }) {
  const close = useWorkspaceStore(s => s.setLeftSidebarOpen);
  const id = useCanvasStore(s => s.activeCanvasId);
  return <div className="desk-side desk-map-directory">
    <div className="desk-bar desk-brand" data-tauri-drag-region="">
      <ListTree /><strong>{zh ? "画布目录" : "Canvas directory"}</strong>
      <button className="desk-icon ml-auto" aria-label={zh ? "收起画布目录" : "Close canvas directory"}
        onClick={() => close(false)}><X /></button>
    </div>
    <LeftSidebar embedded outline={<Outline key={id} zh={zh} />} />
    {children}
  </div>;
}

export function CanvasDetails({ zh }: Props) {
  const close = useWorkspaceStore(s => s.setRightSidebarOpen);
  const selected = useCanvasStore(s => s.selectedNodeId);
  const { rightPanelMode, setRightPanelMode } = useInspectorStore();
  const modes = [["auto", zh ? "节点" : "Node"], ["agent", "Agent"], ["context", zh ? "上下文" : "Context"]] as const;
  return <div className="desk-resources desk-map-details">
    <div className="desk-bar">
      {modes.map(([mode, label]) => <button className="desk-link" key={mode}
        aria-pressed={rightPanelMode === mode} onClick={() => setRightPanelMode(mode)}>{label}</button>)}
      <button className="desk-icon ml-auto" aria-label={zh ? "收起详情" : "Close inspector"}
        onClick={() => close(false)}><X /></button>
    </div>
    {rightPanelMode === "auto" && !selected ?
      <div className="desk-node-hint"><FileStack size={22} />
        <p>{zh ? "选择节点以查看和编辑" : "Select a node to inspect and edit"}</p>
        <button className="desk-link" onClick={() => useWorkspaceStore.getState().setLeftSidebarOpen(true)}>
          <ListTree />{zh ? "从目录查找" : "Browse directory"}
        </button>
      </div> :
      <ErrorBoundary fallbackTitle={zh ? "详情加载失败" : "Inspector error"}>
        <Suspense fallback={<p className="desk-note" role="status">{zh ? "正在打开详情…" : "Opening inspector…"}</p>}>
          <Inspector embedded />
        </Suspense>
      </ErrorBoundary>}
  </div>;
}
