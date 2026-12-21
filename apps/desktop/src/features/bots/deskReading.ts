import { useLayoutEffect, useState } from "react";
import type { Reading } from "./TimelineViewport";

type Tabs = Record<string, { tabs: string[]; active: string }>;
const positions = new Map<string, Map<string, Reading>>();
const sessions = new Map<string, Tabs>();

export function useDeskReading(workspaceId: string, canvasId: string) {
  const key = JSON.stringify([workspaceId, canvasId]);
  const [perBot, setTabs] = useState<Tabs>(() => sessions.get(key) ?? {});
  const [reading] = useState(() => ({ current: positions.get(key) ?? new Map<string, Reading>() }));
  useLayoutEffect(() => {
    sessions.set(key, perBot);
    positions.set(key, reading.current);
  }, [key, perBot, reading]);
  return { reading, perBot, setTabs };
}
