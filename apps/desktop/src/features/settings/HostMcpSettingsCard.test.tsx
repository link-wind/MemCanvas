import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { runtimeSync } from "../../runtime/runtimeSync";
import { HostMcpNotice } from "../chat/HostMcpNotice";
import { HostMcpSettingsCard } from "./HostMcpSettingsCard";

const view = {
  builtin_memcanvas_enabled: true,
  servers: [{ name: "docs", transport: "stdio", command: "node", enabled: true, args: ["docs.js"],
    env_keys: ["TOKEN", "OTHER"], header_keys: [], url: null, cwd: null }],
  shadowed_by_agent: { codex: ["memcanvas"], agy: ["docs"] },
};
function setup() {
  const api = {
    getHostMcpServers: vi.fn().mockResolvedValue(view),
    addHostMcpServer: vi.fn().mockResolvedValue(view),
    toggleBuiltinMcp: vi.fn().mockResolvedValue({ ...view, builtin_memcanvas_enabled: false }),
    deleteHostMcpServer: vi.fn().mockResolvedValue({ ...view, servers: [] }),
    patchHostMcpServer: vi.fn().mockResolvedValue(view),
  };
  render(<HostMcpSettingsCard api={api as unknown as MemCanvasApiClient} t={zh => zh} />);
  return api;
}
const click = (text: string) => fireEvent.click(screen.getByRole("button", { name: text }));
const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
afterEach(() => { cleanup(); useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true); });

it("toggles the built-in, diagnoses shadowing and only submits explicit credential changes", async () => {
  const api = setup();
  await screen.findByText("Codex 自有配置优先");
  expect(screen.getByText("Antigravity (agy) 自有配置优先")).toBeVisible();
  const builtin = screen.getByRole("switch", { name: "memcanvas" });
  fireEvent.click(builtin);
  await waitFor(() => expect(builtin).not.toBeChecked());
  expect(api.toggleBuiltinMcp).toHaveBeenCalledWith(false);
  expect(screen.getByText("2 项密钥已设置")).toBeVisible();
  click("编辑");
  expect(screen.getByLabelText("环境变量")).toHaveValue("");
  fireEvent.click(screen.getByLabelText("OTHER"));
  fill("启动命令", "python");
  click("保存服务");
  expect(api.patchHostMcpServer).toHaveBeenCalledWith("docs", {
    command: "python", cwd: null, args: ["docs.js"], env: {}, remove_env_keys: ["OTHER"],
  });
  await screen.findByText("添加 MCP 服务");
  click("删除");
  expect(api.deleteHostMcpServer).not.toHaveBeenCalled();
  click("确认删除");
  await waitFor(() => expect(screen.queryByText("docs")).toBeNull());
});

it("validates HTTP and preserves equals signs in header values", async () => {
  const api = setup();
  await screen.findByText("添加 MCP 服务");
  click("添加 MCP 服务");
  fill("服务名称", "remote");
  click("HTTP");
  fill("服务地址", "file:///private");
  click("保存服务");
  expect(screen.getByRole("alert")).toBeVisible();
  expect(api.addHostMcpServer).not.toHaveBeenCalled();
  fill("服务地址", "https://example.test/mcp");
  fill("请求头", "Authorization=Bearer demo==");
  click("保存服务");
  expect(api.addHostMcpServer).toHaveBeenCalledWith({
    name: "remote", transport: "http", url: "https://example.test/mcp", headers: { Authorization: "Bearer demo==" },
  });
  await waitFor(() => expect(screen.queryByLabelText("请求头")).toBeNull());
});

it("updates only the affected session and clears its notice on the next launch", async () => {
  const read = vi.fn().mockResolvedValue({ session_id: "s", changed_since_launch: {} });
  useWorkspaceStore.setState({ client: { getSessionMcpStatus: read } as unknown as MemCanvasApiClient });
  const { container, rerender } = render(<HostMcpNotice id="s" zh />);
  expect(container).toBeEmptyDOMElement();
  const send = (sid: string) => runtimeSync.apply({ event_type: "mcp.updated", payload: { affected_session_ids: [sid] } });
  send("other");
  expect(read).toHaveBeenCalledTimes(1);
  read.mockResolvedValueOnce({ session_id: "s", changed_since_launch: { docs: "removed" } });
  send("s");
  await screen.findByText(/宿主机 MCP「docs」已变更/);
  rerender(<HostMcpNotice id="s" runId="next" zh />);
  await waitFor(() => expect(container).toBeEmptyDOMElement());
});
