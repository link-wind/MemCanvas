import { useLayoutEffect } from "react";
import { RepoImage } from "./RepoLink";
import { RewindDialog } from "./RewindDialog";
import { forkTurn } from "../../stores/threadDelivery";
import { ArrowUp, GitFork, RotateCcw, Copy, Pin, Quote } from "lucide-react";
import { useRef, useState, type ReactNode } from "react";
import { useComposerMediaStore } from "./composer/useComposerMediaStore";
import type { ThreadRun } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";
import type { MessageAnchor } from "./MessageRail";

export function followUps(run?: ThreadRun): MessageAnchor[] {
  if (!run) return [];
  return (
    run.codexTurn?.accepted_inputs ??
    run.result?.coding_summary?.accepted_inputs ??
    run.result?.cost?.coding_summary?.accepted_inputs ??
    run.record?.cost?.coding_summary?.accepted_inputs ??
    []
  ).map((text, index) => ({
    id: run.id + ":" + index,
    text,
  }));
}

export function Message({
  message, attachments,
  runId,
  latest,
  sessionId,
  time,
  children,
  zh,
}: {
  message: MessageAnchor;
  attachments?: unknown;
  runId?: string;
  latest?: boolean;
  sessionId?: string;
  time?: string;
  children?: ReactNode;
  zh: boolean;
}) {
  const [pinned, setPinned] = useState(false);
  const user = children == null;
  const root = useRef<HTMLDivElement>(null);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const label = user ? zh ? "回滚到此消息" : "Rewind" : zh ? "分叉会话" : "Fork";
  async function changeHistory() {
    if (!sessionId || !runId || busy) return;
    if (user) return setConfirm(true);
    setBusy(true);
    try {
      await forkTurn(sessionId, runId);
    } catch (error) {
      reportError(error);
    } finally {
      setBusy(false);
    }
  }
  const date = time && new Date(time);
  const copy = async () => {
    await navigator.clipboard.writeText(message.text);
    useWorkspaceStore.getState().pushToast(zh ? "已复制" : "Copied", "info");
  };
  const author = user ? (zh ? "你" : "You") : "Agent";
  const quote = () => {
    if (sessionId) useComposerMediaStore.getState().setReplyTarget(sessionId, {
      messageId: message.id, text: message.text, author,
    });
  };
  return (
    <div ref={root} className="chat-message" data-latest={latest} data-message={message.id} data-author={author} data-pinned={pinned}>
      {confirm && sessionId && runId && (
        <RewindDialog sid={sessionId} runId={runId} prompt={message.text} zh={zh}
          close={() => setConfirm(false)} />
      )}
      {children ?? <UserBubble text={message.text} attachments={attachments} zh={zh} />}
      <div className="chat-actions" data-user={user}>
        {date && Number.isFinite(+date) && (
          <time dateTime={time}>
            {date.toLocaleTimeString(zh ? "zh" : "en", { hour: "2-digit", minute: "2-digit" })}
          </time>
        )}
        <button
          type="button"
          aria-label={zh ? "复制消息" : "Copy message"}
          onClick={() => void copy().catch(reportError)}
        >
          <Copy size={13} />
        </button>
        {sessionId && (
          <button type="button" aria-label={zh ? "引用回复" : "Quote reply"} onClick={quote}>
            <Quote size={13} />
          </button>
        )}
        <button
          type="button"
          aria-label={zh ? "标记消息" : "Mark message"}
          aria-pressed={pinned}
          onClick={() => setPinned(!pinned)}
        >
          <Pin size={13} />
        </button>
        {sessionId && runId && <button type="button" aria-label={label} title={label} disabled={busy}
          onClick={() => void changeHistory()}>
          {user ? <RotateCcw size={14} /> : <GitFork size={14} />}
        </button>}
        {!user && (message.text.length >= 800 || message.text.split("\n").length > 16) &&
          <button type="button" aria-label={zh ? "回到回复顶部" : "Scroll to top"}
            onClick={() => root.current?.scrollIntoView({ behavior: "smooth", block: "start" })}>
            <ArrowUp size={14} />
          </button>}
      </div>
    </div>
  );
}

export function UserBubble({ text, zh, attachments }: { text: string; zh: boolean; attachments?: unknown }) {
  const body = useRef<HTMLParagraphElement>(null);
  const [long, measure] = useState(false);
  const [expanded, expand] = useState(false);
  useLayoutEffect(() => {
    const node = body.current!;
    const reveal = () => expand(true);
    node.addEventListener("beforematch", reveal);
    const inspect = () => measure(node.scrollHeight >= 22 * (parseFloat(getComputedStyle(document.documentElement).fontSize) || 16));
    inspect();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(inspect);
    observer?.observe(node);
    return () => {
      observer?.disconnect();
      node.removeEventListener("beforematch", reveal);
    };
  }, [text]);
  const images = Array.isArray(attachments) ? attachments.filter(item =>
    item?.kind === "image" && typeof item.id === "string") : [];
  return <>
    {!!images.length && <div className="mc-user-media" data-turn-user>{images.map(item =>
      <RepoImage key={item.id} attachment={item.id} path={item.name || item.id} />)}</div>}
    <p ref={body} className="desk-user" data-turn-user={images.length ? undefined : true}
      data-find-fold data-folded={long && !expanded}>{text}</p>
    {long && <button className="chat-secondary mc-fold" aria-expanded={expanded} onClick={() => expand(!expanded)}>
      {expanded ? zh ? "收起" : "Collapse" : zh ? "展开全部" : "Show all"}
    </button>}
  </>;
}
