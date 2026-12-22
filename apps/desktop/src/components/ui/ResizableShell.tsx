import { useEffect, type ReactNode } from "react";
import {
  Group,
  Panel,
  Separator,
  useDefaultLayout,
  usePanelRef,
  type Layout,
  type LayoutChangedMeta,
} from "react-resizable-panels";
import { cn } from "./cn";

export { Group as ResizableGroup, Panel as ResizablePanel, useDefaultLayout };

export interface ResizableSeamProps {
  id?: string;
  ariaLabel: string;
  className?: string;
}

/** 1px Orca-style split seam with wide invisible grab zone and built-in double-click reset. */
export function ResizableSeam({ id, ariaLabel, className }: ResizableSeamProps) {
  return (
    <Separator
      id={id}
      aria-label={ariaLabel}
      data-slot="resizable-seam"
      className={cn("mc-shell-seam", className)}
    />
  );
}

type SavedWidths = { left?: number; right?: number };

function readSavedWidths(storageId: string): SavedWidths {
  try {
    const raw = window.localStorage.getItem(`${storageId}:px`);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as SavedWidths;
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function writeSavedWidths(storageId: string, patch: SavedWidths) {
  try {
    const next = { ...readSavedWidths(storageId), ...patch };
    window.localStorage.setItem(`${storageId}:px`, JSON.stringify(next));
  } catch {
    /* Storage may be unavailable in restricted contexts. */
  }
}

export interface ResizablePaneShellProps {
  storageId: string;
  left?: ReactNode;
  right?: ReactNode;
  leftLabel?: string;
  rightLabel?: string;
  className?: string;
  children: ReactNode;
}

const LEFT_DEFAULT_PX = 252;
const LEFT_MIN_PX = 196;
const LEFT_MAX_PX = 380;
const RIGHT_DEFAULT_PX = 320;
const RIGHT_MIN_PX = 240;
const RIGHT_MAX_PX = 460;

export function ResizablePaneShell({
  storageId,
  left,
  right,
  leftLabel = "Resize sidebar",
  rightLabel = "Resize inspector",
  className,
  children,
}: ResizablePaneShellProps) {
  const hasLeft = Boolean(left);
  const hasRight = Boolean(right);
  const leftRef = usePanelRef();
  const rightRef = usePanelRef();
  const panelIds = [
    ...(hasLeft ? ["left"] : []),
    "main",
    ...(hasRight ? ["right"] : []),
  ];
  const { defaultLayout, onLayoutChanged: saveGroupLayout } = useDefaultLayout({
    id: storageId,
    panelIds,
    onlySaveAfterUserInteractions: true,
  });

  // Restore persisted side width after Group finishes registering dynamic panel constraints.
  useEffect(() => {
    if (!hasLeft) return;
    const saved = readSavedWidths(storageId).left;
    if (!saved || saved < LEFT_MIN_PX || saved > LEFT_MAX_PX) return;
    const frame = window.requestAnimationFrame(() => {
      try {
        leftRef.current?.resize(saved);
      } catch {
        /* Panel may have unmounted or constraints may still be settling. */
      }
    });
    return () => window.cancelAnimationFrame(frame);
  }, [hasLeft, storageId, leftRef]);

  useEffect(() => {
    if (!hasRight) return;
    const saved = readSavedWidths(storageId).right;
    if (!saved || saved < RIGHT_MIN_PX || saved > RIGHT_MAX_PX) return;
    const frame = window.requestAnimationFrame(() => {
      try {
        rightRef.current?.resize(saved);
      } catch {
        /* Panel may have unmounted or constraints may still be settling. */
      }
    });
    return () => window.cancelAnimationFrame(frame);
  }, [hasRight, storageId, rightRef]);

  function handleLayoutChanged(layout: Layout, meta: LayoutChangedMeta) {
    saveGroupLayout(layout, meta);
    if (!meta.isUserInteraction) return;
    const patch: SavedWidths = {};
    if (hasLeft && leftRef.current) {
      const px = Math.round(leftRef.current.getSize().inPixels);
      if (px >= LEFT_MIN_PX && px <= LEFT_MAX_PX) patch.left = px;
    }
    if (hasRight && rightRef.current) {
      const px = Math.round(rightRef.current.getSize().inPixels);
      if (px >= RIGHT_MIN_PX && px <= RIGHT_MAX_PX) patch.right = px;
    }
    if (patch.left !== undefined || patch.right !== undefined) {
      writeSavedWidths(storageId, patch);
    }
  }

  return (
    <Group
      id={storageId}
      orientation="horizontal"
      defaultLayout={defaultLayout}
      onLayoutChanged={handleLayoutChanged}
      data-slot="resizable-shell"
      className={cn("min-h-0 min-w-0 flex-1", className)}
    >
      {left && (
        <>
          <Panel
            id="left"
            panelRef={leftRef}
            defaultSize={LEFT_DEFAULT_PX}
            minSize={LEFT_MIN_PX}
            maxSize={LEFT_MAX_PX}
            groupResizeBehavior="preserve-pixel-size"
            className="flex min-h-0 min-w-0 flex-col"
          >
            {left}
          </Panel>
          <ResizableSeam id="seam-left" ariaLabel={leftLabel} />
        </>
      )}
      <Panel id="main" minSize={240} className="flex min-h-0 min-w-0 flex-col">
        {children}
      </Panel>
      {right && (
        <>
          <ResizableSeam id="seam-right" ariaLabel={rightLabel} />
          <Panel
            id="right"
            panelRef={rightRef}
            defaultSize={RIGHT_DEFAULT_PX}
            minSize={RIGHT_MIN_PX}
            maxSize={RIGHT_MAX_PX}
            groupResizeBehavior="preserve-pixel-size"
            className="flex min-h-0 min-w-0 flex-col"
          >
            {right}
          </Panel>
        </>
      )}
    </Group>
  );
}
