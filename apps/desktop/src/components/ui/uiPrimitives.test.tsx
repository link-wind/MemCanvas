import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  Badge,
  Button,
  Collapsible,
  IconButton,
  ResizablePaneShell,
  SettingsGroup,
  SettingsRow,
  Switch,
  cn,
} from "./index";

class StubResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", StubResizeObserver);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("UI foundation primitives", () => {
  it("merges conflicting Tailwind utility classes cleanly via cn", () => {
    expect(cn("px-2 text-xs", "px-4", false && "hidden")).toBe("text-xs px-4");
  });

  it("renders CVA Button, IconButton and Badge with data-slot attributes", () => {
    render(
      <div>
        <Button variant="primary" size="sm" className="px-5">
          Save
        </Button>
        <IconButton aria-label="Refresh" size="xs">
          <span>R</span>
        </IconButton>
        <Badge tone="success">Ready</Badge>
      </div>,
    );
    const btn = screen.getByRole("button", { name: "Save" });
    expect(btn).toHaveAttribute("data-slot", "button");
    expect(btn.className).toContain("px-5");
    expect(screen.getByRole("button", { name: "Refresh" })).toHaveAttribute("data-slot", "icon-button");
    expect(screen.getByText("Ready")).toHaveAttribute("data-slot", "badge");
  });

  it("toggles Base UI Switch with accessible role and aria-checked", () => {
    const onCheckedChange = vi.fn();
    render(<Switch checked={false} aria-label="Auto refresh" onCheckedChange={onCheckedChange} />);
    const toggle = screen.getByRole("switch", { name: "Auto refresh" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    fireEvent.click(toggle);
    expect(onCheckedChange).toHaveBeenCalledWith(true, expect.anything());
  });

  it("expands and collapses Base UI Collapsible content", () => {
    render(
      <Collapsible title="Advanced">
        <div>Hidden detail</div>
      </Collapsible>,
    );
    const trigger = screen.getByRole("button", { name: "Advanced" });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Hidden detail")).toBeVisible();
  });

  it("renders SettingsGroup card and SettingsRow semantics", () => {
    render(
      <SettingsGroup title="Preferences" description="Workspace defaults" data-setting="prefs">
        <SettingsRow
          label="Minimap"
          description="Show canvas overview"
          control={<Switch checked aria-label="Minimap" onCheckedChange={() => {}} />}
        />
      </SettingsGroup>,
    );
    expect(screen.getByText("Preferences")).toBeVisible();
    expect(screen.getByText("Show canvas overview")).toBeVisible();
    expect(screen.getByRole("switch", { name: "Minimap" })).toHaveAttribute("aria-checked", "true");
  });

  it("mounts ResizablePaneShell with conditional left and right seams", () => {
    const { rerender } = render(
      <ResizablePaneShell
        storageId="test:shell"
        left={<div>Left rail</div>}
        leftLabel="Resize sidebar"
        rightLabel="Resize inspector"
      >
        <div>Center workspace</div>
      </ResizablePaneShell>,
    );
    expect(screen.getByRole("separator", { name: "Resize sidebar" })).toBeInTheDocument();
    expect(screen.queryByRole("separator", { name: "Resize inspector" })).toBeNull();

    rerender(
      <ResizablePaneShell
        storageId="test:shell"
        left={<div>Left rail</div>}
        right={<div>Right inspector</div>}
        leftLabel="Resize sidebar"
        rightLabel="Resize inspector"
      >
        <div>Center workspace</div>
      </ResizablePaneShell>,
    );
    expect(screen.getByRole("separator", { name: "Resize sidebar" })).toBeInTheDocument();
    expect(screen.getByRole("separator", { name: "Resize inspector" })).toBeInTheDocument();
    expect(screen.getByText("Right inspector")).toBeVisible();
  });
});
