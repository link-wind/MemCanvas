import type {
  UpsertNodeRequest, CanvasDetailResponse, CanvasLintResponse, CanvasModel, CanvasSnapshotDetail,
  CanvasSnapshotSummary, CapsuleContract, CapsuleModel, DriftReport, EdgeModel, EdgeItemRequest,
  UpdateEdgeRequest, ExpandResult, InitFromRepoRequest, InitFromRepoResponse, NodeModel,
  RefreshFingerprintsResponse, ServerEvent, SyncDriftRequest, TraceImpactResult, ViewStateModel,
} from "./types";
import { type Transport } from "./transport";

export function canvasApi(http: Transport) {
  function lintCanvas(canvasId: string): Promise<CanvasLintResponse> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/lint`);
  }

  function listCanvases(): Promise<CanvasModel[]> {
    return http.request("/api/canvases");
  }

  function createCanvas(title: string, description = ""): Promise<CanvasModel> {
    return http.request("/api/canvases", {
      method: "POST",
      body: JSON.stringify({ title, description }),
    });
  }

  function initFromRepo(body: InitFromRepoRequest): Promise<InitFromRepoResponse> {
    return http.request("/api/canvases/init-from-repo", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  function syncDrift(canvasId: string, body: SyncDriftRequest & { action: "analyze" }): Promise<DriftReport>;
  function syncDrift(
    canvasId: string,
    body: SyncDriftRequest & { action: "refresh_fingerprints" }
  ): Promise<RefreshFingerprintsResponse>;
  function syncDrift(canvasId: string, body: SyncDriftRequest): Promise<DriftReport | RefreshFingerprintsResponse>;
  function syncDrift(canvasId: string, body: SyncDriftRequest): Promise<DriftReport | RefreshFingerprintsResponse> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/sync-drift`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  function deleteCanvas(
    canvasId: string
  ): Promise<{ deleted: boolean; canvas_id: string; title: string }> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}`, {
      method: "DELETE",
    });
  }

  function getCanvasDetail(canvasId: string): Promise<CanvasDetailResponse> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}`);
  }

  function listCanvasEvents(canvasId: string, sinceSeq = 0): Promise<ServerEvent[]> {
    return http.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/events?since_seq=${encodeURIComponent(
        String(sinceSeq)
      )}`
    );
  }

  function upsertNode(
    canvasId: string,
    payload: UpsertNodeRequest
  ): Promise<{ node: NodeModel; working_rev: number }> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/nodes`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  function linkEdge(
    canvasId: string,
    expectedRev: number,
    edge: EdgeItemRequest
  ): Promise<{ edges: EdgeModel[]; working_rev: number }> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/edges`, {
      method: "POST",
      body: JSON.stringify({ expected_rev: expectedRev, edges: [edge] }),
    });
  }

  function updateEdge(
    canvasId: string,
    edgeId: string,
    payload: UpdateEdgeRequest
  ): Promise<{ edge: EdgeModel; working_rev: number }> {
    return http.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/edges/${encodeURIComponent(edgeId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    );
  }

  function deleteEdge(
    canvasId: string,
    edgeId: string,
    expectedRev: number
  ): Promise<{ edge: EdgeModel; working_rev: number }> {
    return http.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/edges/${encodeURIComponent(edgeId)}?expected_rev=${encodeURIComponent(String(expectedRev))}`,
      { method: "DELETE" }
    );
  }

  function saveViewStates(
    canvasId: string,
    items: Array<Pick<ViewStateModel, "node_id" | "x" | "y" | "pinned_by_user" | "pinned_to_context"> &
      Partial<Pick<ViewStateModel, "width" | "height" | "collapsed" | "color">>>
  ): Promise<{ saved: number }> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/view-state`, {
      method: "PUT",
      body: JSON.stringify({ items }),
    });
  }

  function listCapsules(): Promise<CapsuleModel[]> {
    return http.request("/api/capsules");
  }

  function listSnapshots(canvasId: string): Promise<CanvasSnapshotSummary[]> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/snapshots`);
  }

  function getSnapshotDetail(canvasId: string, version: number): Promise<CanvasSnapshotDetail> {
    return http.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/snapshots/${encodeURIComponent(String(version))}`
    );
  }

  function createSnapshot(
    canvasId: string,
    commitMsg: string,
    expectedRev?: number
  ): Promise<{ snapshot: CanvasSnapshotSummary; working_rev: number }> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/snapshots`, {
      method: "POST",
      body: JSON.stringify({
        commit_msg: commitMsg,
        ...(expectedRev !== undefined ? { expected_rev: expectedRev } : {}),
      }),
    });
  }

  function getCapsule(capsuleId: string): Promise<{
    capsule: CapsuleModel;
    snapshot: { nodes: NodeModel[] };
    caveat_titles?: Record<string, string>;
  }> {
    return http.request(`/api/capsules/${encodeURIComponent(capsuleId)}`);
  }

  function packCanvas(
    canvasId: string,
    expectedRev: number,
    contract: CapsuleContract
  ): Promise<{ capsule: CapsuleModel; working_rev: number }> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/pack`, {
      method: "POST",
      body: JSON.stringify({ expected_rev: expectedRev, contract }),
    });
  }

  function compactSubcanvas(
    canvasId: string,
    payload: {
      node_ids: string[];
      subcanvas_title?: string;
      purpose?: string;
      caveats?: string[];
      expected_rev?: number;
    }
  ): Promise<{
    source_canvas_id: string;
    working_rev: number;
    sub_canvas_id: string;
    sub_canvas_title: string;
    capsule_id: string;
    mount_node_id: string;
    mount_node_title: string;
    archived_node_ids: string[];
    internal_edge_count: number;
    rewired_edge_count: number;
  }> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/compact`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  function importCapsule(
    canvasId: string,
    expectedRev: number,
    capsuleId: string,
    nodeId?: string
  ): Promise<{ node: NodeModel; working_rev: number }> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/import`, {
      method: "POST",
      body: JSON.stringify({
        expected_rev: expectedRev,
        capsule_id: capsuleId,
        ...(nodeId ? { node_id: nodeId } : {}),
      }),
    });
  }

  function traceImpact(canvasId: string, nodeId?: string): Promise<TraceImpactResult> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/trace-impact`, {
      method: "POST",
      body: JSON.stringify({ node_id: nodeId ?? null }),
    });
  }

  function expandCapsule(
    capsuleId: string,
    payload: { query?: string; token_budget?: number; max_depth?: number; via_canvas_id?: string }
  ): Promise<ExpandResult> {
    return http.request(`/api/capsules/${encodeURIComponent(capsuleId)}/expand`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  return {
    lintCanvas, listCanvases, createCanvas, initFromRepo, syncDrift, deleteCanvas, getCanvasDetail,
    listCanvasEvents, upsertNode, linkEdge, updateEdge, deleteEdge, saveViewStates, listCapsules,
    listSnapshots, getSnapshotDetail, createSnapshot, getCapsule, packCanvas, compactSubcanvas,
    importCapsule, traceImpact, expandCapsule,
  };
}
