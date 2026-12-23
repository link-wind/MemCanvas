import { expect, test } from "@playwright/test";
import { readFile, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { startComposerServer } from "./composerServer";

for (const theme of ["dark", "light"] as const) {
  test(`real reference drift, quiet follow-up and independent bot decisions in ${theme}`, async ({ page, request }) => {
    test.setTimeout(60000);
    const server = await startComposerServer();
    const errors: string[] = [];
    page.on("pageerror", e => errors.push(e.message));
    const button = (name: string) => page.getByRole("button", { name, exact: true });
    const card = page.getByRole("region", { name: "巡检建议" });
    const editor = page.locator(".desk-main .mc-prompt:visible").first();
    const panel = page.locator(".desk-resources");
    const toggle = () => button("切换资源栏").click();
    const quick = async () => {
      const pending = page.waitForResponse(r => r.url().endsWith("/look-around"));
      await button("巡检").click();
      const response = await pending;
      expect(response.request().postDataJSON()).toEqual({ mode: "quick" });
      expect(response.ok()).toBeTruthy();
      return response.json();
    };
    const capture = async (stage: string) => {
      await page.mouse.move(5, 5);
      const overflow = await page.evaluate(() => Math.max(...[
        document.documentElement, ...document.querySelectorAll(
          '.desk-main,.desk-story,.desk-owner,.desk-list,.desk-welcome,[aria-label="巡检建议"]',
        ),
      ].map(n => n.scrollWidth - n.clientWidth)));
      expect(overflow).toBe(0);
      if (process.env.MC_CAPTURES) await page.screenshot({
        path: join(process.env.MC_CAPTURES, `phase2-${theme}-${stage}.png`), animations: "disabled",
      });
    };
    const createBot = async (name: string) => {
      await button("新建 Bot").click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("名称").fill(name);
      await dialog.getByLabel("巡检重点").fill("检查启动入口");
      await button("保存").click();
      await expect(page.locator(".desk-tabs")).toContainText(name);
      if (!await panel.isVisible()) await toggle();
      await expect(panel.locator(".desk-owner")).toContainText(name);
      await expect(card).toHaveCount(0);
    };
    try {
      page.setDefaultTimeout(8000);
      await page.setViewportSize({ width: theme === "dark" ? 1440 : 1024, height: 900 });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      const file = join(server.repo, "app.py");
      const original = await readFile(file, "utf8");
      expect(await request.post(server.url + "/api/workspace/bind-repo", {
        data: { repo_root: server.repo },
      })).toBeOK();
      const seed = await request.post(server.url + "/api/canvases/desk/nodes", { data: {
        kind: "decision", title: "启动入口", content: "由 app.py 启动", expected_rev: 0,
        attachments: [{ type: "code_ref", title: "app.py", uri: file }],
      } });
      expect(seed).toBeOK();
      await writeFile(file, original + "\nprint(greet())\n");
      await page.goto(server.url);
      await expect(editor).toBeVisible();
      await expect(card).toHaveCount(0);
      await toggle();
      const result = await quick();
      expect(result).toMatchObject({ added: 1, open_count: 1, quiet: false });
      await expect(card).toContainText("代码漂移");
      await expect(card).toContainText("app.py");
      await capture("panel");
      await toggle();
      await expect(page.locator(".desk-welcome")).toContainText("代码漂移");
      await capture("welcome");
      await button("开始处理").click();
      await expect(editor).toHaveText(result.suggestions[0].ask);
      await expect(editor).toBeFocused();
      await expect(card).toHaveCount(0);
      await capture("draft");
      await toggle();
      expect(await quick()).toMatchObject({ added: 0, quiet: true, open_count: 0 });
      await createBot("复核");
      await quick();
      await button("忽略").click();
      await expect(card).toHaveCount(0);
      expect(await quick()).toMatchObject({ quiet: true, suggestions: [] });
      await createBot("验收");
      await quick();
      await expect(card).toBeVisible();
      await writeFile(file, original);
      expect(await quick()).toMatchObject({ quiet: true, suggestions: [] });
      await expect(card).toHaveCount(0);
      await expect(editor).toHaveText("");
      await expect(page.locator(".desk-welcome")).toBeVisible();
      await expect(page.locator(".desk-story .chat-card")).toHaveCount(0);
      await capture("resolved");
      expect(errors).toEqual([]);
    } finally {
      server.child.kill();
      await rm(server.root, { recursive: true, force: true, maxRetries: 3 });
    }
  });
}
