import type { CheckoutPreflight, CoordinationEventRecord, DiffLineReference } from "./types";
import type {
  CodeSymbolsImpactResponse, ManagedCheckout, DriftReport, RepoStatusResponse, RepoEntry, RepoFile,
  GitStatus, GitDiff, GitBranches, SwitchBranchRequest,
} from "./types";
import { type Transport } from "./transport";

export function gitApi(http: Transport) {
  function getCodeSymbols(params?: {
    file_path?: string;
    symbol?: string;
    max_depth?: number;
  }): Promise<CodeSymbolsImpactResponse> {
    const query = new URLSearchParams();
    if (params?.file_path) query.set("file_path", params.file_path);
    if (params?.symbol) query.set("symbol", params.symbol);
    if (params?.max_depth !== undefined) query.set("max_depth", String(params.max_depth));
    const qs = query.toString();
    return http.request(`/api/workspace/code-symbols${qs ? `?${qs}` : ""}`);
  }

  function getRepoFiles(canvasId?: string, checkoutId?: string): Promise<{ bound: boolean; files: RepoEntry[] }> {
    const query = new URLSearchParams();
    if (canvasId) query.set("canvas_id", canvasId);
    if (checkoutId) query.set("checkout_id", checkoutId);
    return http.request(`/api/repo/files${query.size ? "?" + query : ""}`);
  }

  async function getRepoImage(path: string, canvasId: string) {
    const query = new URLSearchParams({ path, canvas_id: canvasId });
    const response = await http.fetchResponse(`/api/repo/image?${query}`);
    return URL.createObjectURL(await response.blob());
  }

  function getRepoFile(path: string, canvasId?: string, checkoutId?: string): Promise<RepoFile> {
    const query = new URLSearchParams({ path });
    if (canvasId) query.set("canvas_id", canvasId);
    if (checkoutId) query.set("checkout_id", checkoutId);
    return http.request(`/api/repo/file?${query}`);
  }

  function getGitBranches(canvasId?: string): Promise<GitBranches> {
    const q = canvasId ? `?canvas_id=${encodeURIComponent(canvasId)}` : "";
    return http.request(`/api/repo/git/branches${q}`);
  }

  function checkoutGitBranch(request: SwitchBranchRequest): Promise<GitBranches> {
    return http.request("/api/repo/git/checkout", { method: "POST", body: JSON.stringify(request) });
  }

  function getGitStatus(checkoutId?: string): Promise<GitStatus> {
    const q = checkoutId ? `?checkout_id=${encodeURIComponent(checkoutId)}` : "";
    return http.request(`/api/repo/git/status${q}`);
  }

  function getTurnDiff(runId: string, path: string, checkoutId?: string | null): Promise<GitDiff> {
    const query = new URLSearchParams({ run_id: runId, path });
    if (checkoutId) query.set("checkout_id", checkoutId);
    return http.request(`/api/repo/git/diff?${query}`);
  }

  function followUpAttempt(task: string, attempt: string, question: string, key: string, evidence_refs?: DiffLineReference[]): Promise<CoordinationEventRecord> {
    return http.request(`/api/tasks/${encodeURIComponent(task)}/attempts/${encodeURIComponent(attempt)}/follow-up`, {
      method: "POST",
      body: JSON.stringify({ question, idempotency_key: key, mode: "read-only", evidence_refs }),
    });
  }

  function getGitDiff(
    path?: string,
    staged = false,
    checkoutId?: string,
    compare?: GitDiff["compare"],
  ): Promise<GitDiff> {
    const query = new URLSearchParams({ staged: String(staged) });
    if (path) query.set("path", path);
    if (checkoutId) query.set("checkout_id", checkoutId);
    if (compare) query.set("compare", compare);
    return http.request(`/api/repo/git/diff?${query}`);
  }

  function preflightCheckout(checkoutId: string): Promise<CheckoutPreflight> {
    return http.request(`/api/checkouts/${encodeURIComponent(checkoutId)}/preflight`, {
      method: "POST",
    });
  }

  function commitCheckoutFiles(
    checkoutId: string,
    body: {
      files: string[];
      message?: string;
      preview?: boolean;
      expected_fingerprints?: Record<string, string>;
    },
  ): Promise<Record<string, unknown>> {
    return http.request(`/api/checkouts/${encodeURIComponent(checkoutId)}/commit`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  function reconcileCheckoutCandidate(checkoutId: string): Promise<Record<string, unknown>> {
    return http.request(`/api/checkouts/${encodeURIComponent(checkoutId)}/reconcile-candidate`, {
      method: "POST",
    });
  }

  function markCheckoutRetested(
    checkoutId: string,
    body: { tested_sha: string; test_summary?: string },
  ): Promise<Record<string, unknown>> {
    return http.request(`/api/checkouts/${encodeURIComponent(checkoutId)}/mark-retested`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  function releaseCheckoutExecutor(checkoutId: string, leaseId?: string): Promise<Record<string, unknown>> {
    return http.request(`/api/checkouts/${encodeURIComponent(checkoutId)}/release`, {
      method: "POST",
      body: JSON.stringify(leaseId ? { lease_id: leaseId } : {}),
    });
  }

  function sendCheckoutFeedback(
    checkoutId: string,
    body: {
      task_id: string;
      item_id: string;
      attempt_id: string;
      plan_revision: number;
      path: string;
      compare: "working" | "staged" | "unstaged" | "untracked" | "branch";
      side: "old" | "new";
      line_start: number;
      line_end: number;
      expected_fingerprint: string;
      content: string;
    },
  ): Promise<Record<string, unknown>> {
    return http.request(`/api/checkouts/${encodeURIComponent(checkoutId)}/feedback`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  function listCheckouts(): Promise<ManagedCheckout[]> {
    return http.request("/api/checkouts");
  }

  function getCheckoutDiff(id: string): Promise<GitDiff> {
    return http.request(`/api/checkouts/${encodeURIComponent(id)}/diff`);
  }

  function mergeCheckout(
    id: string,
    expected?: { expected_source_sha: string; expected_target_sha: string },
  ): Promise<{ status: "merged"; drift_report: DriftReport | { error: string } }> {
    return http.request(`/api/checkouts/${encodeURIComponent(id)}/merge`, {
      method: "POST", body: expected && JSON.stringify(expected),
    });
  }

  function discardCheckout(id: string, force = false): Promise<{ status: "discarded" }> {
    return http.request(`/api/checkouts/${encodeURIComponent(id)}/discard`, {
      method: "POST", body: JSON.stringify({ force }),
    });
  }

  function getRepoStatus(canvasId?: string): Promise<RepoStatusResponse> {
    const query = canvasId ? `?canvas_id=${encodeURIComponent(canvasId)}` : "";
    return http.request(`/api/workspace/repo-status${query}`);
  }

  return {
    getRepoImage, getGitBranches, checkoutGitBranch, getCodeSymbols, getRepoFiles, getRepoFile, getGitStatus, getTurnDiff, followUpAttempt, getGitDiff,
    preflightCheckout, commitCheckoutFiles, reconcileCheckoutCandidate, markCheckoutRetested,
    releaseCheckoutExecutor, sendCheckoutFeedback, listCheckouts, getCheckoutDiff, mergeCheckout,
    discardCheckout, getRepoStatus,
  };
}
