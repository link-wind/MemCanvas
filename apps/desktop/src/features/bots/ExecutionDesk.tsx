import { ArrowLeft, Maximize2, Minimize2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { AgentSession, BotTask } from "../../api/types";
import { ResizeHandle, SelectMenu } from "../../components/ui";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { AgentsStage } from "../agents/AgentsStage";
import { reportError } from "../agents/dispatch";
import { readPreference, savePreference } from "./useBotHome";

export type Pair = [string, string];

export function ExecutionDesk({
  pair,
  onChange,
  sessions,
  taskForSession,
  close,
  zh,
  storage,
}: {
  pair: Pair;
  onChange: (pair: Pair) => void;
  sessions: AgentSession[];
  taskForSession: (sessionId: string) => BotTask | undefined;
  close: () => void;
  zh: boolean;
  storage: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [focus, setFocus] = useState<number | null>(null);
  const [ratio, setRatio] = useState(Number(readPreference(storage + ":width")) || 0.5);
  useEffect(() => {
    const observer = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    observer.observe(host.current!);
    requestAnimationFrame(() => host.current?.querySelector("button")?.focus());
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    for (const id of pair) {
      const session = useAgentThreadsStore.getState().sessionsById[id];
      if (session) void useAgentThreadsStore.getState().loadHistory(session.canvas_id, id).catch(reportError);
    }
  }, [pair]);
  const min = Math.min(340, Math.floor(width / 2));
  const left = Math.max(min, Math.min(width - min, Math.floor(width * ratio)));
  function resize(value: number) {
    setRatio(value);
    savePreference(storage + ":width", String(value));
  }
  return (
    <div className="desk-dual" ref={host}>
      {pair.map((id, index) => {
        const s = sessions.find((row) => row.id === id);
        const label = index ? (zh ? "右侧会话" : "Right session") : zh ? "左侧会话" : "Left session";
        return (
          <section
            key={index}
            hidden={focus != null && focus !== index}
            aria-label={label}
            style={{ width: focus != null ? "100%" : index ? width - left : left }}
          >
            {index === 1 && focus == null && (
              <ResizeHandle
                ariaLabel={zh ? "调整分栏" : "Resize panes"}
                min={min}
                max={width - min}
                value={left}
                direction={1}
                onResize={(w) => resize(w / width)}
                onReset={() => resize(0.5)}
              />
            )}
            <div className="desk-pane">
              <div className="desk-bar" data-tauri-drag-region="">
                {(index === 0 || focus === 1) && (
                  <button className="desk-link" onClick={close}>
                    <ArrowLeft />
                    {zh ? "返回" : "Back"}
                  </button>
                )}
                <SelectMenu
                  size="sm"
                  ariaLabel={label}
                  value={id}
                  options={sessions.map((row) => ({
                    value: row.id,
                    label: row.title || row.id,
                    description: row.executor + " · " + row.id.slice(-6),
                    disabled: pair[1 - index] === row.id,
                  }))}
                  onSelect={(value) => onChange(index === 0 ? [value, pair[1]] : [pair[0], value])}
                />
                <button
                  className="desk-icon ml-auto"
                  aria-label={focus == null ? (zh ? "聚焦" : "Focus") : zh ? "恢复分屏" : "Restore panes"}
                  onClick={() => setFocus(focus == null ? index : null)}
                >
                  {focus == null ? <Maximize2 /> : <Minimize2 />}
                </button>
              </div>
              {s ? (
                <AgentsStage parallel session={s} key={s.id} compact task={taskForSession(s.id)} />
              ) : (
                <p className="desk-note">
                  {zh ? "会话不可用，请重新选择" : "Session unavailable. Select another."}
                </p>
              )}
            </div>
          </section>
        );
      })}
    </div>
  );
}
