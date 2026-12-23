import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import { RideAlongBadge } from "../chat/RideAlongBadge";
import { MemorySalvageDrawer } from "./MemorySalvageDrawer";
import { MemoryTidyDrawer } from "./MemoryTidyDrawer";

afterEach(cleanup);
const button = (name: string | RegExp) => screen.getByRole("button", { name });

it("MemoryTidyDrawer previews without writing, applies the exact snapshot and undoes after reopening", async () => {
  const ops = [
    { op: "merge", refs: ["a", "b"], titles: ["保留项", "旧项"], keep_ref: "a" },
    { op: "retire", ref: "c" }, { op: "demote", refs: ["d"], topic: "notes" },
  ];
  let latest: null | { status: string; run_id: string } = null;
  const api = {
    latestMemoryTidy: vi.fn(async () => latest),
    previewMemoryTidy: vi.fn(async () => ({ snapshot_rev: 7, total_active: 8, max_loss: 2, ops,
      skipped: [{ reason: "protected_owner_or_secret" }, { reason: "loss_cap_25pct" }] })),
    applyMemoryTidy: vi.fn(async () => {
      latest = { status: "applied", run_id: "run" };
      return { ...latest, can_undo: true };
    }),
    undoMemoryTidy: vi.fn(async () => { latest = null; }),
  };
  const drawer = <MemoryTidyDrawer client={api as unknown as MemCanvasApiClient} canvasId="c" revision={0} zh />;
  const view = render(drawer);
  fireEvent.click(button("整理记忆"));
  const preview = await screen.findByRole("region", { name: "整理预览" });
  for (const s of ["合并", "归档失效记忆", "归类", "受保护", "超过 25%", "保留项"]) expect(preview).toHaveTextContent(s);
  expect(api.applyMemoryTidy).not.toHaveBeenCalled();
  fireEvent.click(button("应用整理"));
  expect(api.applyMemoryTidy).toHaveBeenCalledWith("c", { expected_rev: 7, ops });
  await screen.findByText("撤销上次整理");
  view.unmount();
  render(drawer);
  fireEvent.click(await screen.findByText("撤销上次整理"));
  expect(api.undoMemoryTidy).toHaveBeenCalledWith("c", "run");
  await waitFor(() => expect(screen.queryByText("撤销上次整理")).toBeNull());
});

it("MemorySalvageDrawer keeps the original text and only acts on the selected decision", async () => {
  const candidates = [
    { day: "2026-03-05", source: "memory", candidate_hash: "one", content: "我决定用 A。", superseded_note: "改用 B" },
    { day: "2026-03-06", source: "run", candidate_hash: "two", content: "Owner picked C." },
  ];
  const api = {
    listMemorySalvage: vi.fn(async () => ({ candidates: [...candidates] })),
    restoreMemorySalvage: vi.fn(async () => candidates.shift()),
    dismissMemorySalvage: vi.fn(async () => candidates.pop()),
  };
  const view = render(<MemorySalvageDrawer client={api as unknown as MemCanvasApiClient} canvasId="c" revision={0} zh />);
  const toggle = await screen.findByRole("button", { name: /决策打捞/ });
  expect(screen.queryByText("我决定用 A。")).toBeNull();
  fireEvent.click(toggle);
  const panel = screen.getByRole("region");
  expect(panel).toHaveTextContent("可能已被后续结论替代");
  expect(panel).toHaveTextContent("改用 B");
  expect(panel).toHaveTextContent("历史对话");
  fireEvent.click(screen.getAllByText("原样恢复")[0]);
  expect(api.restoreMemorySalvage).toHaveBeenCalledWith("c", "one");
  await waitFor(() => expect(screen.queryByText("我决定用 A。")).toBeNull());
  fireEvent.click(button("忽略"));
  expect(api.dismissMemorySalvage).toHaveBeenCalledWith("c", "two");
  await waitFor(() => expect(view.container).toBeEmptyDOMElement());
});

it("RideAlongBadge has no empty footprint and discloses delivered summaries only on demand", () => {
  const view = render(<RideAlongBadge entries={[]} zh />);
  expect(view.container).toBeEmptyDOMElement();
  view.rerender(<RideAlongBadge entries={[{ kind: "code_drift", summary: "app.py" }]} zh />);
  const badge = button("已随行同步 1 条项目变更");
  expect(badge).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByText(/app.py/)).toBeNull();
  fireEvent.click(badge);
  expect(screen.getByRole("list")).toHaveTextContent("代码漂移 · app.py");
  fireEvent.click(badge);
  expect(screen.queryByRole("list")).toBeNull();
});
