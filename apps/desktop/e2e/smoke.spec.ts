import { execFileSync, spawn, type ChildProcess, type ChildProcessByStdio } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, mkdtemp, readFile, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import type { Readable } from "node:stream";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

const desktopDir = fileURLToPath(new URL("../", import.meta.url));
const venvServer = join(desktopDir, "../../.venv/bin/memcanvas-server");
const repoName = "fixture-repo";
const sourceName = "source.py";
const canvasTitle = "Browser regression repository";
const addedNodeTitle = "Review repository changes";
const memory = "# Repository memory\n\nVerify source changes against mounted references.\n";
const codingPrompt = "Update the mounted source fixture.";
const liveOutput = "Inspecting the mounted fixture.";
const finalOutput = "Updated the mounted fixture.";

const gitEnvironment = {
  PATH: process.env.PATH,
  GIT_CONFIG_GLOBAL: "/dev/null",
  GIT_CONFIG_NOSYSTEM: "1",
};

let root: string;
let repo: string;
let source: string;
let releaseFile: string;
let baseURL: string;
let server: ChildProcess | undefined;
let serverLog = "";

function waitForServer(child: ChildProcessByStdio<null, Readable, Readable>): Promise<string> {
  return new Promise((resolve, reject) => {
    const lines = createInterface({ input: child.stdout });
    const timer = setTimeout(() => {
      finish(new Error(`Timed out waiting for memcanvas-server readiness.\n${serverLog}`));
    }, 15_000);
    const onError = (error: Error) => finish(new Error(
      "Could not launch memcanvas-server. Run uv sync at the repository root or install it on PATH.",
      { cause: error },
    ));
    const onClose = (code: number | null) => finish(new Error(
      `memcanvas-server exited before readiness (code ${code}).\n${serverLog}`,
    ));

    function finish(result: Error | string) {
      clearTimeout(timer);
      lines.close();
      child.off("error", onError);
      child.off("close", onClose);
      if (result instanceof Error) reject(result);
      else resolve(result);
    }

    child.once("error", onError);
    child.once("close", onClose);
    lines.on("line", (line) => {
      if (!line.startsWith("{")) return;
      try {
        const ready = JSON.parse(line);
        if (ready.event === "ready" && ready.host === "127.0.0.1" && ready.port > 0) {
          finish(`http://127.0.0.1:${ready.port}`);
        }
      } catch (error) {
        finish(new Error(`Invalid memcanvas-server handshake: ${line}`, { cause: error }));
      }
    });
  });
}

async function stopServer(child: ChildProcess) {
  if (!child.pid || child.exitCode !== null || child.signalCode !== null) return;
  await new Promise<void>((resolve) => {
    const timer = setTimeout(() => child.kill("SIGKILL"), 5_000);
    child.once("close", () => {
      clearTimeout(timer);
      resolve();
    });
    child.kill("SIGTERM");
  });
}

async function switchToEnglish(page: Page) {
  await page.getByRole("button", { name: /Workspace menu|工作区菜单/ }).click();
  await page.getByRole("menuitem", { name: "Switch to English" }).click();
}

test.beforeAll(async ({ request }) => {
  const dist = join(desktopDir, "dist");
  if (!existsSync(join(dist, "index.html"))) {
    throw new Error("Run npm --prefix apps/desktop run build before the browser E2E suite.");
  }

  root = await mkdtemp(join(await realpath(tmpdir()), "memcanvas-e2e-"));
  repo = join(root, repoName);
  source = join(repo, sourceName);
  await mkdir(repo);
  await writeFile(source, "value = 1\n");

  const git = (...args: string[]) => execFileSync("git", ["-C", repo, ...args], {
    encoding: "utf8",
    env: gitEnvironment,
    timeout: 5_000,
  }).trim();
  git("init", "--quiet", "--initial-branch=main");
  git("add", sourceName);
  const initialRevision = git(
    "-c", "user.name=MemCanvas E2E",
    "-c", "user.email=e2e@example.invalid",
    "commit-tree", git("write-tree"), "-m", "Seed fixture repository",
  );
  git("update-ref", "HEAD", initialRevision);

  const providers = join(root, "providers.toml");
  await writeFile(providers, '[providers.magpie]\nbase_url = "http://127.0.0.1:1/v1"\n');
  const child = spawn(existsSync(venvServer) ? venvServer : "memcanvas-server", [
    "--dev",
    "--host", "127.0.0.1",
    "--port", "0",
    "--workspace", join(root, "starter"),
    "--workspaces-root", root,
    "--web-dist", dist,
    "--parent-pid", String(process.pid),
  ], {
    cwd: root,
    env: { ...gitEnvironment, MEMCANVAS_PROVIDERS_TOML: providers, PYTHONDONTWRITEBYTECODE: "1" },
    stdio: ["ignore", "pipe", "pipe"],
  });
  server = child;
  child.stderr.on("data", (chunk) => { serverLog = (serverLog + chunk).slice(-16_000); });
  baseURL = await waitForServer(child);

  // Dev mode seeds its initial workspace. Open a fresh project before launching the browser.
  const opened = await request.post(`${baseURL}/api/workspace/open`, {
    data: { workspace_dir: join(root, "project") },
  });
  await expect(opened).toBeOK();

  const cli = join(root, "coding-fixture");
  releaseFile = join(root, "finish-coding");
  await writeFile(cli, `#!/bin/sh
set -eu
[ "$PWD" = "\${0%/*}/${repoName}" ] || exit 1
packet=$(cat)
case "$packet" in
  *'${codingPrompt}'*) ;;
  *) exit 2 ;;
esac
printf '%s\\n' '${liveOutput}'
i=0
while [ ! -f "\${0%/*}/finish-coding" ]; do
  [ "$i" -lt 150 ] || exit 3
  i=$((i + 1))
  sleep 0.1
done
printf 'value = 3\\n' > ${sourceName}
printf '%s\\n' '${finalOutput}'
`, { mode: 0o700 });

  const preferences = await request.put(`${baseURL}/api/workspace/coding-preferences`, {
    data: {
      preferred_coding_agent: "custom",
      auto_sync_drift_after_code_run: true,
      cli_overrides: { custom: cli },
    },
  });
  await expect(preferences).toBeOK();
});

test.afterAll(async ({}, testInfo) => {
  try {
    if (server) await stopServer(server);
    if (serverLog) await testInfo.attach("memcanvas-server", { body: serverLog, contentType: "text/plain" });
  } finally {
    if (root) await rm(root, { recursive: true, force: true });
  }
});

test("repository canvas, workspace settings, drift and a live coding run", async ({ page, request }) => {
  const nodes = page.locator(".react-flow__node");
  const addedNode = nodes.getByText(addedNodeTitle, { exact: true });
  const settings = page.getByRole("dialog", { name: "Settings" });
  const memoryTab = settings.getByRole("tabpanel", { name: "Project Memory" });

  await test.step("bind a Git repo and initialize its scanned canvas", async () => {
    await page.goto(baseURL);
    await switchToEnglish(page);
    await page.getByRole("button", { name: "Workspace menu" }).click();
    await page.getByRole("menuitem", { name: "Open Project…" }).click();
    const workspace = page.getByRole("dialog", { name: "Open Project" });
    await expect(workspace.getByRole("button", { name: "Initialize Canvas" })).toBeHidden();
    await workspace.getByText("Advanced", { exact: true }).click();
    await workspace.getByLabel("Local project folder").fill(repo);
    await workspace.getByRole("button", { name: "Bind folder to current project", exact: true }).click();
    await expect(workspace.getByText(repo, { exact: true })).toBeVisible();
    await workspace.getByLabel("Canvas title (optional)").fill(canvasTitle);
    const aiToggle = workspace.getByLabel("Run AI architecture analysis after initialization");
    if (await aiToggle.isChecked()) await aiToggle.uncheck();
    await workspace.getByRole("button", { name: "Initialize Canvas", exact: true }).click();
    await expect(workspace).toBeHidden();
    await expect(nodes.getByText(repoName, { exact: true })).toBeVisible();
    await expect(nodes.getByText("Repository scan scope", { exact: true })).toBeVisible();
  });

  await test.step("create a canvas node and undo and redo the edit", async () => {
    const toolbar = page.getByRole("toolbar", { name: "Canvas actions" });
    await toolbar.getByRole("button", { name: "Add", exact: true }).click();
    const quickAdd = page.getByRole("dialog", { name: "New Semantic Node" });
    const nodeTypes = quickAdd.getByRole("radiogroup", { name: "Node type" });
    await expect(nodeTypes.getByRole("radio")).toHaveCount(3);
    await expect(quickAdd.getByRole("radio", { name: "Reference" })).toBeHidden();
    await quickAdd.getByText("More types", { exact: true }).click();
    await quickAdd.getByRole("radio", { name: "Reference" }).click();
    await quickAdd.getByPlaceholder("Node title...").fill(addedNodeTitle);
    await quickAdd.getByRole("button", { name: "Create Node" }).click();
    await expect(addedNode).toBeVisible();
    await toolbar.getByRole("button", { name: "Undo" }).click();
    await expect(addedNode).toHaveCount(0);
    await toolbar.getByRole("button", { name: "Redo" }).click();
    await expect(addedNode).toBeVisible();
  });

  await test.step("find a legacy-kind node across canvases in Assets & Search", async () => {
    const sidebar = page.getByRole("complementary", { name: "Canvases" });
    await sidebar.getByRole("button", { name: /^主架构画布/ }).click();
    await sidebar.getByRole("tab", { name: "Assets & Search" }).click();
    await sidebar.getByRole("textbox", { name: "Search project" }).fill(addedNodeTitle);
    await sidebar.getByRole("button", { name: "Search", exact: true }).click();
    await sidebar.getByRole("button", { name: new RegExp(addedNodeTitle) }).click();
    await expect(addedNode).toBeVisible();
    const inspector = page.getByRole("complementary", { name: "Node details" });
    await expect(inspector.locator("summary").filter({ hasText: "More types" })).toContainText("Reference");
    await sidebar.getByRole("tab", { name: "Canvases" }).click();
    await inspector.getByRole("button", { name: "Agent", exact: true }).click();
  });

  await test.step("use Cmd+K to center a matching node on another canvas", async () => {
    const response = await request.get(`${baseURL}/api/workspace/tree`);
    const tree = await response.json() as {
      canvases: Array<{ id: string; title: string; nodes: Array<{ id: string; title: string }> }>;
    };
    const target = tree.canvases.find((canvas) => canvas.title === canvasTitle)!;
    const node = target.nodes.find((item) => item.title === addedNodeTitle)!;
    const detail = await (await request.get(`${baseURL}/api/canvases/${target.id}`)).json();
    const edited = await request.post(`${baseURL}/api/canvases/${target.id}/nodes`, {
      data: {
        expected_rev: detail.canvas.working_rev, node_id: node.id, kind: "reference",
        title: node.title, content: "viewport-index-term",
      },
    });
    await expect(edited).toBeOK();
    const positioned = await request.put(`${baseURL}/api/canvases/${target.id}/view-state`, {
      data: { items: [{ node_id: node.id, x: 3200, y: 2400, pinned_by_user: true }] },
    });
    await expect(positioned).toBeOK();
    const sidebar = page.getByRole("complementary", { name: "Canvases" });
    await sidebar.getByRole("button", { name: /^主架构画布/ }).click();
    await page.keyboard.press("Control+k");
    const search = page.getByRole("combobox", { name: "Search nodes, canvases, or commands..." });
    await expect(search).toBeFocused();
    await page.keyboard.type("viewport-index-term");
    await expect(page.getByRole("option", { name: new RegExp(addedNodeTitle) })).toBeVisible();
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("complementary", { name: "Node details" })).toBeVisible();
    await expect(async () => {
      const card = await nodes.filter({ hasText: addedNodeTitle }).boundingBox();
      const viewport = await page.locator(".react-flow").boundingBox();
      expect(card && viewport).toBeTruthy();
      expect(Math.abs(card!.x + card!.width / 2 - (viewport!.x + viewport!.width / 2))).toBeLessThan(35);
      expect(Math.abs(card!.y + card!.height / 2 - (viewport!.y + viewport!.height / 2))).toBeLessThan(35);
    }).toPass();
    await page.getByRole("complementary", { name: "Node details" }).getByRole("button", { name: "Agent", exact: true }).click();
  });

  await test.step("persist project memory and download Markdown and ZIP", async () => {
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    await expect(settings.getByRole("tab")).toHaveCount(3);
    await settings.getByRole("tab", { name: "Project Memory" }).click();
    await memoryTab.getByLabel("MEMORY.md").fill(memory);
    await memoryTab.getByRole("button", { name: "Save memory" }).click();
    await expect(memoryTab.getByText(`Saved ${Buffer.byteLength(memory)} bytes`)).toBeVisible();

    await page.reload();
    await switchToEnglish(page);
    await page.getByRole("complementary", { name: "Canvases" })
      .getByRole("button", { name: new RegExp(`^${canvasTitle}`) }).click();
    await expect(addedNode).toBeVisible();
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    await settings.getByRole("tab", { name: "Project Memory" }).click();
    await expect(memoryTab.getByLabel("MEMORY.md")).toHaveValue(memory);
    await settings.getByRole("tab", { name: "Export & Advanced" }).click();
    const backupTab = settings.getByRole("tabpanel", { name: "Export & Advanced" });
    const [markdownDownload] = await Promise.all([
      page.waitForEvent("download"),
      backupTab.getByRole("button", { name: "Download .md" }).click(),
    ]);
    expect(markdownDownload.suggestedFilename()).toMatch(/\.md$/);
    const markdown = await readFile(await markdownDownload.path(), "utf8");
    expect(markdown).toContain(canvasTitle);
    expect(markdown).toContain(addedNodeTitle);
    expect(markdown).toMatch(/```mermaid\r?\nflowchart /);

    const [backupDownload] = await Promise.all([
      page.waitForEvent("download"),
      backupTab.getByRole("button", { name: "Download workspace ZIP" }).click(),
    ]);
    expect(backupDownload.suggestedFilename()).toBe("project_backup.zip");
    const zip = await readFile(await backupDownload.path());
    expect(zip.subarray(0, 4)).toEqual(Buffer.from([0x50, 0x4b, 0x03, 0x04]));
    expect(zip.includes(Buffer.from("memcanvas.db"))).toBe(true);
    expect(zip.includes(Buffer.from("MEMORY.md"))).toBe(true);
    await settings.getByRole("button", { name: "Close settings" }).click();
  });

  await test.step("detect and refresh a stale mounted reference", async () => {
    await writeFile(source, "value = 2\n");
    await page.getByRole("button", { name: "Drift Sync" }).click();
    const drift = page.getByRole("dialog", { name: "Drift Sync" });
    await expect(drift.getByRole("heading", { name: "Stale references" })).toBeVisible();
    await expect(drift.getByRole("button", { name: /source\.py/ })).toBeVisible();
    await drift.getByRole("button", { name: "Refresh SHA-256" }).click();
    await expect(drift.getByText("No code drift detected")).toBeVisible();
    await expect(drift.getByRole("heading", { name: "Stale references" })).toBeHidden();
    await drift.getByRole("button", { name: "Close drift panel" }).click();
  });

  await test.step("run the configured CLI and show its streamed output, changed file and drift actions", async () => {
    const copilot = page.getByRole("complementary", { name: "Agent copilot" });
    await copilot.getByRole("tab", { name: "Code" }).click();
    const selector = copilot.getByRole("button", { name: "Code Agent" });
    await expect(selector).toContainText("Custom CLI");
    await selector.click();
    await page.getByRole("menuitemradio", { name: /Custom CLI/ }).click();
    await copilot.getByRole("textbox", { name: "Coding task" }).fill(codingPrompt);
    await copilot.getByRole("button", { name: "Run", exact: true }).click();
    await expect(copilot.getByText(liveOutput, { exact: true })).toBeVisible();
    await expect(copilot.getByRole("button", { name: "Stop", exact: true })).toBeVisible();
    const sidebar = page.getByRole("complementary", { name: "Canvases" });
    await sidebar.getByRole("button", { name: /^主架构画布/ }).click();
    await expect(copilot.getByRole("button", { name: "Stop", exact: true })).toBeVisible();
    await expect(copilot.getByText(`Run started on ${canvasTitle}`)).toBeVisible();
    await copilot.getByRole("button", { name: "Return to run canvas" }).click();
    await writeFile(releaseFile, "");

    const summary = copilot.getByRole("region", { name: "Coding result" });
    await expect(copilot.getByText(finalOutput, { exact: false })).toBeVisible();
    await expect(summary.getByText("Exit 0", { exact: true })).toBeVisible();
    await expect(summary.getByText(repo, { exact: true })).toBeVisible();
    await expect(summary.getByRole("heading", { name: "Changed files (1)" })).toBeVisible();
    await expect(summary.getByText(sourceName, { exact: true })).toBeVisible();
    await expect(summary.getByText(/1 stale · 0 missing/)).toBeVisible();
    await expect(summary.getByRole("button", { name: "Ask Architect to Sync" })).toBeEnabled();
    await summary.getByRole("button", { name: "Refresh SHA-256" }).click();
    await expect(summary.getByText("SHA-256 refreshed", { exact: true })).toBeVisible();
    expect(await readFile(source, "utf8")).toBe("value = 3\n");
  });
});

test("opens a regular folder and previews an uploaded asset without showing Git controls", async ({ page, request }) => {
  const folder = join(root, "notes-project");
  await mkdir(folder);
  await writeFile(join(folder, "README.md"), "# Project notes\n");
  await page.goto(baseURL);
  await switchToEnglish(page);
  await page.getByRole("button", { name: "Workspace menu" }).click();
  await page.getByRole("menuitem", { name: "Open Project…" }).click();
  const dialog = page.getByRole("dialog", { name: "Open Project" });
  await dialog.getByLabel("Local project folder").fill(folder);
  await dialog.getByRole("button", { name: "Open Project" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.locator(".react-flow__node").getByText("notes-project", { exact: true })).toBeVisible();

  const status = await request.get(`${baseURL}/api/workspace/repo-status`);
  await expect(status).toBeOK();
  expect(await status.json()).toMatchObject({ bound: true, is_git_repo: false, repo_root: folder });
  await expect(page.getByRole("button", { name: "Drift Sync" })).toHaveCount(0);
  await expect(page.getByRole("tablist", { name: "Copilot mode" })).toHaveCount(0);

  const sidebar = page.getByRole("complementary", { name: "Canvases" });
  await sidebar.getByRole("tab", { name: "Assets & Search" }).click();
  await sidebar.locator('input[type="file"]').setInputFiles({
    name: "review.ts", mimeType: "text/plain", buffer: Buffer.from("const finding = 'verified';"),
  });
  const asset = sidebar.getByRole("button", { name: "review.ts", exact: true });
  await asset.click();
  const preview = page.getByRole("dialog", { name: "review.ts" });
  await expect(preview.getByText("const finding = 'verified';")).toBeVisible();
  await preview.getByRole("button", { name: "Close dialog" }).click();
  await sidebar.getByRole("button", { name: "Add to canvas" }).click();
  await expect(page.locator(".react-flow__node").getByText("review.ts", { exact: true }).first()).toBeVisible();

  await page.setViewportSize({ width: 1024, height: 720 });
  await expect(sidebar).toBeHidden();
  await page.getByRole("button", { name: "Toggle left sidebar" }).click();
  await expect(sidebar).toBeVisible();
  await expect(page.getByRole("complementary", { name: /Node details|Agent copilot/ })).toBeHidden();
  await page.getByRole("button", { name: "Toggle right panel" }).click();
  await expect(sidebar).toBeHidden();
  await expect(page.getByRole("complementary", { name: /Node details|Agent copilot/ })).toBeVisible();
});

test("supports dark mode persistence, resizable panels, node toolbar, context menu, and shortcuts", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  const pageErrors: string[] = [];
  page.on("pageerror", (err) => pageErrors.push(err.message));

  await page.goto(baseURL);
  await switchToEnglish(page);
  await expect(page.locator(".react-flow__node").first()).toBeVisible();

  // 1. OKLCH Dark Mode quick toggle + persistence across reload + clean revert to system
  await page.getByRole("button", { name: "Switch to dark theme" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator('meta[name="color-scheme"]')).toHaveAttribute("content", "dark");

  await page.reload();
  await switchToEnglish(page);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "Switch to light theme" }).click();
  await expect(page.locator("html")).not.toHaveAttribute("data-theme");
  await expect(page.locator('meta[name="color-scheme"]')).toHaveAttribute("content", "light dark");

  // 2. Resizable split pane keyboard resize & double-click reset
  const leftSep = page.getByRole("separator", { name: /Resize left sidebar/ });
  const beforeVal = Number(await leftSep.getAttribute("aria-valuenow"));
  await leftSep.focus();
  await page.keyboard.press("ArrowRight");
  await expect(leftSep).toHaveAttribute("aria-valuenow", String(beforeVal + 16));
  await leftSep.dblclick();
  await expect(leftSep).toHaveAttribute("aria-valuenow", "264");

  // 3. Live React Flow NodeToolbar on selected node + right-click CanvasContextMenu
  const firstNode = page.locator(".react-flow__node").first();
  await firstNode.click();
  const nodeToolbar = page.getByRole("toolbar", { name: "Node quick actions" });
  await expect(nodeToolbar).toBeVisible();
  await nodeToolbar.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByRole("complementary", { name: "Agent copilot" })).toBeVisible();

  await firstNode.click({ button: "right" });
  await expect(page.getByRole("menu", { name: "Canvas context menu" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu", { name: "Canvas context menu" })).toBeHidden();

  // 4. Contextual AI Context Preview inside Agent panel + Keyboard Shortcuts modal (?) + sidebar shortcut ([)
  await page.getByRole("complementary", { name: "Agent copilot" }).getByRole("button", { name: "AI Context" }).click();
  await expect(page.getByRole("region", { name: "Token budget allocation" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Copy for AI" })).toBeVisible();

  await page.keyboard.press("?");
  const shortcutsDialog = page.getByRole("dialog", { name: "Keyboard Shortcuts" });
  await expect(shortcutsDialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(shortcutsDialog).toBeHidden();

  const leftSidebar = page.getByRole("complementary", { name: "Canvases" });
  await expect(leftSidebar).toBeVisible();
  await page.keyboard.press("[");
  await expect(leftSidebar).toBeHidden();
  await page.keyboard.press("[");
  await expect(leftSidebar).toBeVisible();

  expect(pageErrors).toEqual([]);
});
