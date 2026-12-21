import { runtimeSync } from "../runtime/runtimeSync";
import { create } from "zustand";
import { ApiError } from "../api/client";
import type {
  CheckoutPreflight,
  ManagedCheckout,
  CodeSymbolsImpactResponse,
  GitDiff,
  GitStatus,
  RepoEntry,
  RepoFile,
  TraceImpactResult,
} from "../api/types";
import { useCanvasStore } from "./useCanvasStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

interface RepoState {
  checkouts: ManagedCheckout[];
  checkoutId?: string;
  preflight?: CheckoutPreflight;
  discardFiles?: string[];
  changing: boolean;
  selectCheckout(id?: string): void;
  changeCheckout(action: "merge" | "discard", force?: boolean): Promise<void>;
  runPreflight(): Promise<CheckoutPreflight | undefined>;
  reconcileCandidate(): Promise<void>;
  markRetested(testedSha: string, summary?: string): Promise<void>;
  releaseExecutor(): Promise<void>;
  files: RepoEntry[];
  git: GitStatus | null;
  path?: string;
  file?: RepoFile;
  diff?: GitDiff;
  compare: NonNullable<GitDiff["compare"]>;
  staged: boolean;
  mode: "files" | "git";
  selection?: [number, number];
  symbols?: CodeSymbolsImpactResponse;
  impact?: TraceImpactResult;
  error?: string;
  busy: boolean;
  reset(): void;
  refresh(): Promise<void>;
  openFile(path: string): Promise<void>;
  openDiff(path?: string, staged?: boolean, compare?: GitDiff["compare"]): Promise<void>;
  selectLine(line: number, extend: boolean): void;
  attach(nodeId: string): Promise<void>;
  lookupSymbols(): Promise<void>;
  trace(nodeId: string): Promise<void>;
}

const emptyView = {
  path: undefined,
  file: undefined,
  diff: undefined,
  compare: "working" as const,
  selection: undefined,
  symbols: undefined,
  impact: undefined,
  error: undefined,
  busy: false,
  staged: false,
};
const initial = {
  ...emptyView,
  checkouts: [],
  checkoutId: undefined,
  preflight: undefined,
  discardFiles: undefined,
  changing: false,
  mode: "files" as const,
  files: [],
  git: null,
};

// A subsequent background refresh must not erase the reason a merge was denied.
// Keep the decision only while both revisions and the conditions it checked match.
function matchesPreflight(pf: CheckoutPreflight, item: ManagedCheckout, root: GitStatus, git: GitStatus) {
  if (pf.checkout_id !== item.id || pf.source_sha !== item.head_sha || pf.target_sha !== root.head_sha ||
      pf.source_sha !== git.head_sha || pf.target_branch !== item.target_branch || item.status !== "ready") return false;
  const blockedBy = (code: string) => !pf.can_fast_forward && pf.reasons.some(r => r.code === code);
  return blockedBy("dirty_worktree") === !!item.dirty && blockedBy("dirty_worktree") === !git.clean &&
    blockedBy("dirty_target") === !root.clean && blockedBy("wrong_target") === (root.branch !== item.target_branch) &&
    blockedBy("run_active") === !!item.running &&
    pf.candidate_verified === !!(item.candidate_verified && item.candidate_tested_sha === item.head_sha);
}

export const useRepoStore = create<RepoState>((set, get) => {
  let view = 0;
  let tree = 0;
  let trace = 0;
  function scope() {
    const { workspace, client } = useWorkspaceStore.getState();
    const canvas = useCanvasStore.getState().activeCanvasId ?? undefined;
    const version = view;
    const checkout = get().checkoutId;
    const current = () => {
      const now = useWorkspaceStore.getState();
      return (
        now.client === client &&
        checkout === get().checkoutId &&
        workspace?.workspace_dir === now.workspace?.workspace_dir &&
        workspace?.repo_root === now.workspace?.repo_root &&
        canvas === (useCanvasStore.getState().activeCanvasId ?? undefined)
      );
    };
    const visible = () => current() && version === view;
    const fail = (err: unknown) => {
      if (visible()) set({ busy: false, error: err instanceof Error ? err.message : String(err) });
    };
    return { client, canvas, current, visible, fail };
  }
  return {
    ...initial,
    reset() {
      view++;
      tree++;
      set(initial);
    },
    selectCheckout(checkoutId) {
      if (checkoutId === get().checkoutId) return;
      view++;
      tree++;
      set({
        ...emptyView,
        checkoutId,
        preflight: undefined,
        files: [],
        mode: "files",
        changing: false,
        discardFiles: undefined,
      });
      void get().refresh();
    },
    async runPreflight(): Promise<CheckoutPreflight | undefined> {
      const { client, current } = scope();
      const id = get().checkoutId;
      if (!client || !id) return undefined;
      try {
        const pf = await client.preflightCheckout(id);
        if (current()) set({ preflight: pf, error: undefined });
        return pf;
      } catch (err) {
        if (current()) set({ error: err instanceof Error ? err.message : String(err) });
        return undefined;
      }
    },
    async reconcileCandidate() {
      const { client, current } = scope();
      const id = get().checkoutId;
      if (!client || !id || get().changing) return;
      set({ changing: true, error: undefined });
      try {
        const res = await client.reconcileCheckoutCandidate(id);
        if (!current()) return;
        const cand = res.candidate as ManagedCheckout | undefined;
        if (cand?.id) {
          get().selectCheckout(cand.id);
          await get().openDiff();
        }
      } catch (err) {
        if (current()) set({ error: err instanceof Error ? err.message : String(err) });
      } finally {
        if (current()) set({ changing: false });
      }
    },
    async markRetested(testedSha, summary) {
      const { client, current } = scope();
      const id = get().checkoutId;
      if (!client || !id || get().changing) return;
      set({ changing: true, error: undefined });
      try {
        await client.markCheckoutRetested(id, { tested_sha: testedSha, test_summary: summary });
        if (!current()) return;
        await Promise.all([get().refresh(), get().runPreflight()]);
      } catch (err) {
        if (current()) set({ error: err instanceof Error ? err.message : String(err) });
      } finally {
        if (current()) set({ changing: false });
      }
    },
    async releaseExecutor() {
      const { client, current } = scope();
      const id = get().checkoutId;
      if (!client || !id || get().changing) return;
      set({ changing: true, error: undefined });
      try {
        await client.releaseCheckoutExecutor(id);
        if (current()) await get().refresh();
      } catch (err) {
        if (current()) set({ error: err instanceof Error ? err.message : String(err) });
      } finally {
        if (current()) set({ changing: false });
      }
    },
    async changeCheckout(action, force = false) {
      const { client, current, canvas } = scope();
      const { checkoutId, changing } = get();
      if (!checkoutId || changing || !client) return;
      set({ changing: true, error: undefined, discardFiles: undefined });
      try {
        if (action === "merge") {
          const checked = get().preflight ?? await get().runPreflight();
          if (!current() || !checked?.can_fast_forward || checked.checkout_id !== checkoutId ||
              !checked.source_sha || !checked.target_sha) return;
          const result = await client.mergeCheckout(checkoutId, {
            expected_source_sha: checked.source_sha,
            expected_target_sha: checked.target_sha,
          });
          if (!current()) return;
          set({ preflight: undefined });
          runtimeSync.taskChanged(get().checkouts.find(c => c.id === checkoutId)?.attempt_link?.task_id);
          if ("error" in result.drift_report) set({ error: result.drift_report.error });
          await Promise.all([get().refresh(), useWorkspaceStore.getState().refreshRepoStatus(canvas)]);
        } else {
          await client.discardCheckout(checkoutId, force);
          if (current()) get().selectCheckout();
        }
      } catch (err) {
        if (!current()) return;
        if (action === "merge") set({ preflight: undefined });
        const diagnostic = err instanceof ApiError ? err.details : undefined;
        const files = diagnostic?.files ?? [];
        const confirm = action === "discard" && diagnostic?.reason === "dirty_worktree";
        set({
          error: [err instanceof Error ? err.message : String(err), ...files.slice(0, 8)].join(" · "),
          discardFiles: confirm ? files : undefined,
        });
      } finally {
        if (current()) set({ changing: false });
      }
    },
    async refresh() {
      const ticket = ++tree;
      const { client, canvas, current } = scope();
      if (!client) return;
      try {
        const id = get().checkoutId;
        const rootGit = await client.getGitStatus();
        if (ticket !== tree || !current()) return;
        const checkouts = rootGit.is_git_repo ? await client.listCheckouts() : [];
        if (ticket !== tree || !current()) return;
        const item = checkouts.find((c) => c.id === id);
        if (id && (!item || item.error)) {
          view++;
          set({
            ...emptyView,
            git: rootGit,
            preflight: undefined,
            checkouts,
            files: [],
            error: item?.error ?? "Worktree unavailable",
          });
          return;
        }
        const git = id ? await client.getGitStatus(id) : rootGit;
        if (ticket !== tree || !current()) return;
        const pf = get().preflight;
        set({ git, checkouts, preflight: pf && item && matchesPreflight(pf, item, rootGit, git) ? pf : undefined });
        const listing = await client.getRepoFiles(item?.canvas_id ?? canvas, id);
        if (ticket === tree && current()) set({ files: listing.files });
      } catch (err) {
        if (ticket === tree && current()) set({ error: String(err) });
      }
    },
    async openFile(path) {
      view++;
      const { client, canvas, visible, fail } = scope();
      if (!client) return;
      set({ ...emptyView, path, mode: "files", busy: true });
      try {
        const id = get().checkoutId;
        const file = await client.getRepoFile(path, id ? undefined : canvas, id);
        if (visible()) set({ file, busy: false });
      } catch (err) {
        fail(err);
      }
    },
    async openDiff(path, staged = false, compare) {
      view++;
      const { client, visible, fail } = scope();
      if (!client) return;
      const effCompare: NonNullable<GitDiff["compare"]> =
        compare ?? (staged ? "staged" : "working");
      set({ ...emptyView, path, mode: "git", staged, compare: effCompare, busy: true });
      try {
        const id = get().checkoutId;
        const diff =
          id && !path && !compare
            ? await client.getCheckoutDiff(id)
            : compare
              ? await client.getGitDiff(path, staged, id, compare)
              : await client.getGitDiff(path, staged, id);
        if (visible()) set({ diff, busy: false });
      } catch (err) {
        fail(err);
      }
    },
    selectLine(line, extend) {
      set({ selection: [extend ? (get().selection?.[0] ?? line) : line, line] });
    },
    async attach(nodeId) {
      const { file, selection } = get();
      if (!file || !selection || get().checkoutId) return;
      const { visible, current } = scope();
      const saved = await useCanvasStore.getState().attachNodeArtifact(nodeId, {
        type: "code_ref",
        uri: file.uri,
        title: file.path,
        line_start: Math.min(...selection),
        line_end: Math.max(...selection),
      });
      if (!saved || !current()) return;
      if (visible()) await get().openFile(file.path);
      if (current()) await get().refresh();
    },
    async lookupSymbols() {
      const { client, visible, fail } = scope();
      const path = get().path;
      if (!client || !path) return;
      try {
        const symbols = await client.getCodeSymbols({ file_path: path });
        if (visible()) set({ symbols });
      } catch (err) {
        fail(err);
      }
    },
    async trace(nodeId) {
      const ticket = ++trace;
      const { client, canvas, visible, fail } = scope();
      if (!client || !canvas) return;
      try {
        const impact = await client.traceImpact(canvas, nodeId);
        if (visible() && ticket === trace) set({ impact });
      } catch (err) {
        if (ticket === trace) fail(err);
      }
    },
  };
});
