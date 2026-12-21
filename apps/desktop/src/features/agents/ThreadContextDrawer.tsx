import { Workflow } from "lucide-react";
import { useEffect, useState } from "react";
import type { AgentSession, CompiledContextResponse, NodeModel } from "../../api/types";
import { Button } from "../../components/ui";
import type { ThreadRun } from "../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "./dispatch";

export function BoundNodes({ nodes }: { nodes: NodeModel[] }) {
  const focus = useWorkspaceStore((s) => s.focusCanvasNode);
  return nodes.map((n) => (
    <Button key={n.id} size="xs" className="max-w-52" onClick={() => focus(n.id, n.canvas_id)}>
      <Workflow size={13} />
      <span className="truncate">{n.title}</span>
    </Button>
  ));
}

export function ThreadContextDrawer({
  session,
  run,
  nodes,
}: {
  session: AgentSession;
  run?: ThreadRun;
  nodes: NodeModel[];
}) {
  const { client, locale, openRepoDiff, repoStatus } = useWorkspaceStore();
  const zh = locale === "zh";
  const [preview, setPreview] = useState<CompiledContextResponse>();
  const summary =
    run?.result?.coding_summary ?? run?.result?.cost?.coding_summary ?? run?.record?.cost?.coding_summary;
  const budget = summary?.packet_budget;
  const candidate = summary?.candidate_drift;
  const edges = useCanvasStore((s) => s.detail?.edges);
  const caveats =
    edges?.filter(
      (e) => e.status === "active" && ["contradicts", "qualifies", "supersedes"].includes(e.relation),
    ) ?? [];
  const steps = run?.result?.traces ?? run?.record?.traces ?? run?.liveSteps ?? [];
  useEffect(() => {
    let live = true;
    void client
      ?.compileCanvasContext(session.canvas_id, {
        query: run?.prompt,
        focused_node_ids: session.bound_node_ids,
        token_budget: 2400,
      })
      .then((res) => {
        if (live) setPreview(res);
      })
      .catch((err) => {
        if (live) reportError(err);
      });
    return () => {
      live = false;
    };
  }, [client, session.id, run?.id]);
  return (
    <aside className="w-64 shrink-0 space-y-4 overflow-y-auto border-l border-border-subtle bg-surface-subtle p-4 text-xs text-ink-secondary xl:w-72">
      <h2 className="text-sm font-semibold text-ink-primary">{zh ? "上下文" : "Context"}</h2>
      <BoundNodes nodes={nodes} />
      {run && (
        <section className="space-y-1">
          <h3 className="font-medium">{zh ? "运行用量" : "Run usage"}</h3>
          {steps.map((s) => (
            <p key={s.step}>
              {zh ? "步骤" : "Step"} {s.step} · {s.compiled_tokens} tokens
            </p>
          ))}
          {budget && (
            <p>
              {zh ? "源码" : "Code"} {budget.code_ref_tokens} · {zh ? "红线" : "Caveats"}{" "}
              {budget.caveat_tokens}
            </p>
          )}
        </section>
      )}
      {summary && (
        <>
          {summary.checkout_id && (
            <section className="space-y-1">
              <h3 className="font-medium">{zh ? "候选变更" : "Candidate changes"}</h3>
              <button
                className="break-all text-left font-mono text-accent-link hover:underline"
                onClick={() => void openRepoDiff(undefined, false, summary.checkout_id ?? undefined)}
              >
                {summary.branch}
              </button>
              {candidate &&
                ("error" in candidate ? (
                  <p>{candidate.error}</p>
                ) : (
                  <p>
                    {zh ? "漂移引用" : "Stale references"} · {candidate.stale_items.length}
                    {" / "}
                    {zh ? "受影响节点" : "Affected nodes"} · {candidate.impact.affected_node_ids.length}
                  </p>
                ))}
            </section>
          )}
          <section className="space-y-1">
            <h3 className="font-medium">
              {zh ? "变更文件" : "Changed files"} · {summary.changed_files.length}
            </h3>
            {summary.changed_files.map((path) => (
              <button
                key={path}
                className="block w-full truncate text-left text-accent-link hover:underline"
                title={path}
                onClick={() =>
                  void openRepoDiff(
                    path,
                    !summary.checkout_id &&
                      repoStatus?.dirty_files.some((f) => f.path === path && f.status[1] === " "),
                    summary.checkout_id ?? undefined,
                  )
                }
              >
                {path}
              </button>
            ))}
          </section>
          <section>
            <h3 className="font-medium">
              {zh ? "注入红线" : "Injected caveats"} · {summary.injected_caveats.length}
            </h3>
            {summary.injected_caveats.map((c, i) => (
              <p key={i} className="mt-1 break-words">
                {c.summary || String(c.rationale || c.src_summary || c.ref || c.kind)}
              </p>
            ))}
          </section>
        </>
      )}
      {!summary && caveats.length > 0 && (
        <section className="space-y-1">
          <h3 className="font-medium">{zh ? "画布红线" : "Canvas caveats"}</h3>
          {caveats.map((e) => (
            <p key={e.id}>
              {e.relation} · {e.rationale}
            </p>
          ))}
        </section>
      )}
      {preview && (
        <section className="space-y-2">
          <h3 className="font-medium">
            {zh ? "当前画布编译预览" : "Current canvas preview"} · {preview.estimated_tokens} tokens
          </h3>
          {preview.report?.node_decisions.map((n) => (
            <div key={n.node_ref}>
              <span className="font-medium text-ink-primary">{n.title}</span> · {n.decision} · {n.tokens}
              <p className="text-ink-muted">{n.reason}</p>
            </div>
          ))}
          {preview.warnings.map((w) => (
            <p key={w} className="text-warning-ink">
              {w}
            </p>
          ))}
        </section>
      )}
    </aside>
  );
}
