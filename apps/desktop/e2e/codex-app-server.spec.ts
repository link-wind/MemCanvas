import { expect, test } from "@playwright/test";
import { execFileSync, spawn } from "node:child_process";
import { mkdtemp, realpath, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const desktop = fileURLToPath(new URL("../", import.meta.url));

test("Codex App Server in Bot Home: approve, reload, answer and steer", async ({ page, request }) => {
  test.setTimeout(60000);
  page.setDefaultTimeout(8000);
  const root = await mkdtemp(join(await realpath(tmpdir()), "mc-codex-"));
  const dir = join(root, "project");
  const repo = join(root, "repo");
  execFileSync("git", ["init", "-q", "-b", "main", repo]);
  execFileSync("git", [
    "-C",
    repo,
    "-c",
    "user.name=Test",
    "-c",
    "user.email=test@example.com",
    "commit",
    "-qm",
    "Initial",
    "--allow-empty",
  ]);
  const child = spawn(
    join(desktop, "../../.venv/bin/python"),
    [
      join(desktop, "e2e/fixtures/bot_server.py"),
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
        MEMCANVAS_CODEX_BIN: join(desktop, "e2e/fixtures/codex_cli.py"),
        PATH: process.env.PATH,
        MC_FIXTURE_ROOT: root,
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

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
    const bind = await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } });
    expect(bind.ok()).toBeTruthy();
    await page.goto(url);
    await expect(page.locator(".desk-main textarea:visible").first()).toBeVisible();

    const button = (name: string) => page.getByRole("button", { name, exact: true });
    const choose = async (label: string, name: string) => {
      await button(label).click();
      await page.getByRole("menuitemradio", { name }).click();
    };
    await expect(button("Agent · 模型")).toContainText("Codex CLI");
    await expect(button("协议")).toHaveCount(0);
    await choose("权限", "询问");
    await button("Agent · 模型").click();
    await page.getByText("高级选项", { exact: true }).click();
    await page.getByLabel("模型", { exact: true }).fill("steer");
    await button("应用").click();
    const composer = page.locator(".desk-main textarea:visible").first();
    await composer.fill("检查 Git 状态");
    await button("运行").click();
    const prompt = page.locator(".desk-question");
    await expect(prompt).toContainText("git status --short");
    await expect(button("本轮全部批准")).toHaveCount(0);
    await page.keyboard.press("Control+Enter");
    await expect(button("批准")).toBeVisible();
    await button("批准").click();
    await expect(prompt).toContainText("选择验证方式");
    await page.reload();
    await expect(prompt).toContainText("选择验证方式");
    await button("本机").click();
    await expect(prompt).toHaveCount(0);
    await expect(page.locator(".mc-status")).toHaveCount(0);
    await composer.fill("检查依赖");
    await composer.press("Control+Enter");
    await expect(page.locator(".desk-main")).toContainText("ready answered done!");
    await expect(page.locator(".desk-user").filter({ hasText: "检查依赖" })).toHaveCount(1);
    await expect(composer).toHaveValue("");
    await expect(button("停止")).toHaveCount(0);
    const runs = await (await request.get(url + "/api/canvases/desk/agent/runs")).json();
    expect(runs).toHaveLength(1);
    expect(runs[0].config.transport).toBe("app-server");
    expect(runs[0].cost.coding_summary.accepted_inputs).toEqual(["检查依赖"]);
    expect(errors).toEqual([]);
  } finally {
    child.kill("SIGTERM");
    await rm(root, { recursive: true, force: true });
  }
});
