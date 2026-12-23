import { memo } from "react";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useLiveStream } from "../../stores/useStreamingTextStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { MarkdownView } from "../inspector/MarkdownView";
import { Message } from "./Message";

interface Props {
  id: string;
  text: string;
  streaming: boolean;
  sessionId?: string;
  canvasId: string;
  latest: boolean;
  time?: string;
  peek?: boolean;
  zh: boolean;
}

// Keep the same message and markdown tree when the terminal record takes over.
export const StreamingMarkdown = memo(function StreamingMarkdown({
  id, text, streaming, sessionId, canvasId, latest, time, peek, zh,
}: Props) {
  const live = useLiveStream(streaming, s => s.textByRun[id]);
  const nodes = useCanvasStore(s => s.detail?.nodes);
  const focus = useWorkspaceStore(s => s.focusCanvasNode);
  const content = live ?? text;
  if (!content) return null;
  return <Message message={{ id: id + ":answer", text: content }} sessionId={sessionId}
    latest={latest} runId={peek || streaming ? undefined : id} time={time} zh={zh}>
    <MarkdownView streaming={streaming} content={content} nodes={nodes}
      onFocusNode={node => focus(node, canvasId)} />
  </Message>;
});

export function StreamGap({ id, gap, zh, running }: { id: string; gap?: boolean; zh: boolean; running: boolean }) {
  const missing = useLiveStream(running, s => s.gapByRun[id]);
  return gap || missing ? <small className="text-warning-ink">
    {zh ? "部分输出已超出回放范围" : "Some output is no longer available."}
  </small> : null;
}
