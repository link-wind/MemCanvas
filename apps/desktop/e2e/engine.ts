import { expect, type Page, test as base } from "@playwright/test";
import { spawn } from "node:child_process";
import { mkdtemp, realpath, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const desktop = fileURLToPath(new URL("../", import.meta.url));

export const test = base.extend<{ legacy: boolean; empty: boolean; v05: boolean; engine: { url: string; root: string } }>({
  empty: [false, { option: true }],
  v05: [false, { option: true }],
  legacy: [false, { option: true }],
  engine: async ({ page, legacy, v05, empty }, use) => {
    page.setDefaultTimeout(10000);

    const root = await mkdtemp(join(await realpath(tmpdir()), "mc-m2-"));
    const dir = join(root, "project");
    const obsoleteCalls: string[] = [];
    page.on("request", (req) => {
      if (/\/api\/(providers|models)\b/.test(req.url())) obsoleteCalls.push(req.url());
    });
    const child = spawn(
      join(desktop, "../../.venv/bin/python"),
      [
        join(desktop, "e2e/fixtures/m2_server.py"),
        "--dev",
        "--port",
        "0",
        "--workspace",
        dir,
        "--workspaces-root",
        root,
        "--web-dist",
        process.env.MC_TEST_DIST || join(desktop, "dist"),
        "--parent-pid",
        String(process.pid),
      ],
      {
        env: {
          HOME: root,
          MC_EMPTY_PROJECT: empty ? "1" : "0",
          MC_V05_COPY: v05 ? "1" : "0",
          MC_LEGACY_COPY: legacy ? "1" : "0",
          PATH: process.env.PATH,
          MC_FIXTURE_ROOT: root,
          MEMCANVAS_CLAUDE_BIN: join(root, "no-claude"),
          MEMCANVAS_CODEX_BIN: join(desktop, "e2e/fixtures/codex_cli.py"),
        },
      },
    );
    let log = "";
    child.stderr.on("data", (chunk) => {
      log = (log + chunk).slice(-8000);
    });
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(String(err)));

    try {
      const url = await new Promise<string>((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error(log)), 12000);
        child.once("exit", () => {
          clearTimeout(timer);
          reject(new Error(log));
        });
        createInterface({ input: child.stdout }).on("line", (line) => {
          if (line.startsWith("{") && JSON.parse(line).event === "ready") {
            clearTimeout(timer);
            resolve("http://127.0.0.1:" + JSON.parse(line).port);
          }
        });
      });

      await use({ url, root });
      expect(errors).toEqual([]);
      expect(obsoleteCalls).toEqual([]);
    } finally {
      child.kill("SIGTERM");
      await rm(root, { recursive: true, force: true });
    }
  },
});

export async function simulateLegacyEmptyWorkspace(page: Page) {
  // Older sidecars can report an empty canvas list without a project registry.
  await page.route("**/api/workspace", async route => route.fulfill({
    json: { ...await (await route.fetch()).json(), project_id: undefined, canvas_count: 0 },
  }), { times: 1 });
  await page.route("**/api/canvases", route => route.fulfill({ json: [] }), { times: 1 });
}
