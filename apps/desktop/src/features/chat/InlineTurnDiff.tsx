import { fileIcon } from "./composer/editorPills";
import { ChevronRight } from "lucide-react";
import { useChatDisclosure } from "./useChatDisclosure";
import { Fragment, useEffect, useContext, useMemo, useState } from "react";
import type { ChangedFileStat, GitDiff } from "../../api/types";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { scope } from "../../runtime/runRegistry";
import { reportError } from "../agents/dispatch";
import { NoteSender, fingerprint, parsePatch, withNotes, withoutSent } from "./diffNotes";
import { askWorker, canFollowUp, type Worker } from "./WorkerFollowUp";

type Target = {
  runId: string;
  sessionId?: string;
  worker?: Worker;
  taskId?: string;
  zh: boolean;
};

function Summary({
  label,
  files,
  open,
  toggle,
}: {
  label: string;
  files: ChangedFileStat[];
  open: boolean;
  toggle: () => void;
}) {
  const Icon = fileIcon(label);
  const slash = label.lastIndexOf("/");
  return (
    <button type="button" className="chat-line chat-stat" aria-expanded={open} onClick={toggle} title={label}>
      {files.length === 1 && <Icon size={14} />}
      <span dir="auto">{label.slice(slash + 1)}</span>
      {slash > 0 && <span className="text-ink-muted">{label.slice(0, slash)}</span>}
      <b>+{files.reduce((n, f) => n + f.additions, 0)}</b>
      <i>-{files.reduce((n, f) => n + f.deletions, 0)}</i>
      <ChevronRight size={13} />
    </button>
  );
}

function FilePatch({ file, runId, sessionId, worker, taskId, zh }: Target & { file: ChangedFileStat }) {
  const [open, setOpen] = useChatDisclosure("file", sessionId, runId, file.path, file.checkout_id);
  const [patch, setPatch] = useState<GitDiff>();
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState<number>();
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const sender = useContext(NoteSender);
  const lines = useMemo(() => parsePatch(patch?.diff ?? ""), [patch]);
  const hunks = useMemo(() => {
    const headers = new Map<number, string>();
    let index = 0;
    for (const line of (patch?.diff ?? "").split("\n")) {
      if (line.startsWith("@@ ")) headers.set(index, line);
      else if (headers.size && /^[ +-]/.test(line)) index++;
    }
    return headers;
  }, [patch]);
  const notes = useAgentThreadsStore((s) => s.notesBySession[sessionId ?? ""]) ?? [];
  const mine = notes.filter((n) => n.runId === runId && n.path === file.path);
  const store = useAgentThreadsStore.getState();
  const review = () =>
    void useWorkspaceStore
      .getState()
      .openRepoDiff(file.path, false, file.checkout_id ?? undefined)
      .catch(reportError);
  useEffect(() => {
    if (!open || patch) return;
    const { client, current } = scope();
    if (!client) return setError(true);
    let live = true;
    setError(false);
    setLoading(true);
    void client
      .getTurnDiff(runId, file.path, file.checkout_id)
      .then((result) => {
        if (live && current()) setPatch(result);
      })
      .catch(() => {
        if (live && current()) setError(true);
      })
      .finally(() => {
        if (live && current()) setLoading(false);
      });
    return () => {
      live = false;
    };
  }, [open, patch, runId, file.path, file.checkout_id]);
  async function stage(index: number) {
    if (!sessionId || busy || !comment.trim()) return;
    setBusy(true);
    const { current } = scope();
    const { text, line, side } = lines[index];
    try {
      const lineTextFingerprint = await fingerprint(text);
      if (!current()) return;
      store.editNotes(sessionId, (prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          runId,
          path: file.path,
          line,
          side,
          lineTextFingerprint,
          linePreview: text.slice(0, 180),
          comment: comment.trim(),
          attached: false,
          targetAttemptId: worker?.attempt_id,
          targetSessionId: worker?.session_id ?? sessionId,
        },
      ]);
      setEditing(undefined);
      setComment("");
    } catch (err) {
      reportError(err);
    } finally {
      setBusy(false);
    }
  }
  function attach() {
    if (!sessionId) return;
    store.editNotes(sessionId, (prev) => prev.map((n) => (n.attached ? n : { ...n, attached: true })));
  }
  async function sendFile() {
    if (!sessionId || busy) return;
    const { current } = scope();
    setBusy(true);
    try {
      if (!worker || !taskId || !canFollowUp(worker)) {
        if (!sender?.current) throw new Error(zh ? "输入框不可用" : "Composer unavailable");
        return await sender.current(mine);
      }
      const key = "notes-" + (await fingerprint(mine.map((n) => n.id).join(",")));
      if (!current()) return;
      const refs = mine.map(({ path, side, line, lineTextFingerprint }) => ({
        path,
        side,
        line,
        lineTextFingerprint,
      }));
      await askWorker(taskId, worker.attempt_id, withNotes("", mine), key, refs);
      if (current()) store.editNotes(sessionId, (prev) => withoutSent(prev, mine));
    } catch (err) {
      reportError(err);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div>
      <Summary label={file.path} files={[file]} open={open} toggle={() => setOpen(!open)} />
      {open && (
        <>
          {loading && <small role="status">{zh ? "加载差异…" : "Loading diff…"}</small>}
          {(error || patch?.truncated || (patch && !lines.length)) && (
            <button className="chat-secondary" onClick={review}>
              {patch?.truncated
                ? zh
                  ? `已截断 · 共 ${patch.total_lines} 行`
                  : `Truncated · ${patch.total_lines} lines`
                : zh
                  ? "预览不可用"
                  : "Preview unavailable"}
              {" · "}
              {zh ? "在 Git 审查中打开完整差异" : "Open full diff in Git review"}
            </button>
          )}
          <div className="chat-patch">
            {lines.map(({ line, side, text }, i) => (
              <Fragment key={i}>
                {hunks.has(i) && <div className="mc-hunk">{hunks.get(i)}</div>}
                <button
                  className={"chat-code " + side}
                  disabled={!sessionId || busy}
                  onClick={() => {
                    setEditing(i);
                    setComment("");
                  }}
                >
                  <span>{line}</span>
                  <span>{side === "add" ? "+" : side === "del" ? "-" : " "}</span>
                  <code>{text}</code>
                </button>
                {editing === i && (
                  <form
                    className="chat-note-form"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void stage(i);
                    }}
                  >
                    <input
                      autoFocus
                      aria-label={zh ? "行批注" : "Line note"}
                      value={comment}
                      maxLength={2000}
                      disabled={busy}
                      onChange={(e) => setComment(e.target.value)}
                    />
                    <button type="button" className="chat-secondary" onClick={() => setEditing(undefined)}>
                      {zh ? "取消" : "Cancel"}
                    </button>
                    <button className="chat-primary" disabled={busy || !comment.trim()}>
                      {zh ? "暂存批注" : "Stage note"}
                    </button>
                  </form>
                )}
              </Fragment>
            ))}
          </div>
          {sessionId && mine.length > 0 && (
            <div className="chat-notes">
              {mine.map((n) => (
                <button
                  className="chat-secondary"
                  key={n.id}
                  title={n.comment}
                  onClick={() => store.editNotes(sessionId, (prev) => prev.filter((v) => v.id !== n.id))}
                >
                  {n.line} · {n.comment} ×
                </button>
              ))}
              <button className="chat-secondary" disabled={busy} onClick={sendFile}>
                {zh ? "发送当前文件批注" : "Send file notes"}
              </button>
              <button className="chat-secondary" disabled={busy} onClick={attach}>
                {zh ? "带入输入框" : "Attach all to composer"} · {notes.length}
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export function InlineTurnDiff({ files, ...target }: Target & { files?: ChangedFileStat[] }) {
  const [open, setOpen] = useChatDisclosure("diff", target.sessionId, target.runId);
  if (!files?.length) return null;
  return (
    <div className="chat-diff">
      {files.length > 1 && (
        <Summary
          label={target.zh ? `${files.length} 个文件变更` : `${files.length} files changed`}
          files={files}
          open={open}
          toggle={() => setOpen(!open)}
        />
      )}
      {(files.length === 1 || open) &&
        files.map((file) => (
          <FilePatch
            key={JSON.stringify([target.sessionId, target.runId, file.path])}
            file={file}
            {...target}
          />
        ))}
    </div>
  );
}
