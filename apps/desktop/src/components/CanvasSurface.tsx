import { createContext, lazy, Suspense, useContext, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { ErrorBoundary } from "./ErrorBoundary";

const Board = lazy(() => import("../features/canvas/CanvasBoard").then(m => ({ default: m.CanvasBoard })));
const CanvasHost = createContext<HTMLDivElement | null>(null);

// Keep one React Flow tree, including viewport and multi-selection, between both layouts.
export function CanvasSurface({ children, mounted }: { children: ReactNode; mounted: boolean }) {
  const [host] = useState(() => {
    const element = document.createElement("div");
    element.className = "absolute inset-0";
    return element;
  });
  return <CanvasHost.Provider value={host}>
    {children}
    {mounted && createPortal(<ErrorBoundary fallbackTitle="Canvas Error">
      <Suspense fallback={null}><Board /></Suspense>
    </ErrorBoundary>, host)}
  </CanvasHost.Provider>;
}

export function CanvasSlot({ active }: { active: boolean }) {
  const slot = useRef<HTMLDivElement>(null);
  const host = useContext(CanvasHost);
  useLayoutEffect(() => {
    if (!host || !slot.current || !active) return;
    slot.current.append(host);
    return () => host.remove();
  }, [active, host]);
  return <div className="relative h-full min-h-0 flex-1" ref={slot} />;
}
