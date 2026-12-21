import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, type MemCanvasApiClient } from "../../api/client";
import type { TaskSnapshot } from "../../api/types";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useDispatchReceipt } from "./useDispatchReceipt";

const snapshot = { draft: {revision: 3, plan_digest: "0123456789abcdef123456789", frozen_rev: 4} } as TaskSnapshot;
const key = "confirm:t:r3:0123456789abcdef";
const record = {
  task_id:"t", plan_id:"plan", confirmation_key:key, draft_revision:3, plan_digest:snapshot.draft.plan_digest,
};

function setup() {
  const confirmTask = vi.fn().mockRejectedValue(new Error("lost"));
  const getTaskConfirmation = vi.fn().mockRejectedValue(new Error("offline"));
  const onResult = vi.fn();
  useWorkspaceStore.setState({
    client: {confirmTask, getTaskConfirmation} as unknown as MemCanvasApiClient, wsConnected: false,
  });
  const open = (project: string) => renderHook(() => useDispatchReceipt(project, "c", "t", snapshot, onResult));
  return { confirmTask, getTaskConfirmation, onResult, open };
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
});

it("checks the original receipt on reconnect, rejecting another task and never issuing a second POST", async () => {
  const {open, confirmTask, getTaskConfirmation, onResult} = setup();
  const first = open("one");
  await act(async () => { await Promise.all([first.result.current.confirm(), first.result.current.confirm()]); });
  expect(first.result.current.phase).toBe("unknown");
  expect(first.result.current.locked).toBe(true);
  first.unmount();
  const other = open("two");
  expect(other.result.current.phase).toBe("idle");
  expect(getTaskConfirmation).toHaveBeenCalledTimes(1);
  other.unmount();
  getTaskConfirmation.mockResolvedValueOnce({...record, task_id:"not-t"}).mockResolvedValueOnce(record);
  const restored = open("one");
  await waitFor(() => expect(restored.result.current.phase).toBe("unknown"));
  expect(onResult).not.toHaveBeenCalled();
  act(() => useWorkspaceStore.setState({wsConnected:true}));
  await waitFor(() => expect(restored.result.current.phase).toBe("recovered"));
  expect(getTaskConfirmation).toHaveBeenLastCalledWith("t", key);
  expect(onResult).toHaveBeenCalledWith(true);
  expect(confirmTask).toHaveBeenCalledTimes(1);
  expect(restored.result.current.locked).toBe(true);
});

it("only unlocks after an authoritative missing receipt and waits for a fresh user click", async () => {
  const {open, confirmTask, getTaskConfirmation, onResult} = setup();
  const page = open("missing");
  await act(async () => { await page.result.current.confirm(); });
  getTaskConfirmation.mockRejectedValueOnce(new ApiError("Unknown confirmation", 404));
  await act(async () => { await page.result.current.check(); });
  expect(page.result.current.phase).toBe("missing");
  expect(page.result.current.locked).toBe(false);
  expect(onResult).toHaveBeenCalledWith(false);
  expect(confirmTask).toHaveBeenCalledTimes(1);
  confirmTask.mockResolvedValueOnce(record);
  await act(async () => { await page.result.current.confirm(); });
  expect(confirmTask).toHaveBeenCalledTimes(2);
  expect(confirmTask.mock.calls[0]).toEqual(confirmTask.mock.calls[1]);
});
