import { expect, test } from "@playwright/test";
import { rm } from "node:fs/promises";
import { join } from "node:path";
import { startComposerServer } from "./composerServer";

for (const theme of ["dark", "light"] as const) {
  test(`5-state work items and foreground auto-ack attention in ${theme}`, async ({ page }) => {
    test.setTimeout(60000);
    const server = await startComposerServer();
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const button = (name: string) => page.getByRole("button", { name, exact: true });
    const editor = page.locator(".desk-main .mc-prompt:visible").first();
    const capture = async (stage: string) => {
      await page.mouse.move(5, 5);
      const overflow = await page.evaluate(() => {
        const nodes = [
          document.documentElement,
          ...document.querySelectorAll(".desk-main, .desk-story, .desk-side, .desk-resources"),
        ];
        return Math.max(0, ...nodes.map((n) => n.scrollWidth - n.clientWidth));
      });
      expect(overflow).toBe(0);
      if (process.env.MC_CAPTURES) {
        await page.screenshot({
          path: join(process.env.MC_CAPTURES, `phase5-${theme}-${stage}.png`),
          animations: "disabled",
        });
      }
    };

    try {
      page.setDefaultTimeout(10000);
      await page.setViewportSize({ width: theme === "dark" ? 1440 : 1024, height: theme === "dark" ? 900 : 680 });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      expect(
        await page.request.post(server.url + "/api/workspace/bind-repo", {
          data: { repo_root: server.repo },
        }),
      ).toBeOK();

      // Open workspace and inspect default canvas/bot via API.
      const workspaceDir = join(server.root, "project");
      const canvases = await (await page.request.get(server.url + "/api/canvases")).json();
      const canvasId = canvases[0].id as string;
      const home = await (
        await page.request.post(`${server.url}/api/canvases/${canvasId}/bot-home`, {
          data: { workspace_dir: workspaceDir },
        })
      ).json();
      const scoutId = home.bot_id as string;
      const workspaceId = home.workspace_id as string;

      // Create a second Bot (Reviewer) and link a waiting + done session to Scout.
      const withReviewer = await (
        await page.request.post(`${server.url}/api/canvases/${canvasId}/bot-home`, {
          data: {
            workspace_dir: workspaceDir,
            workspace_id: workspaceId,
            action: "create",
            name: "审查助手",
            template_key: "reviewer",
          },
        })
      ).json();
      const reviewerId = withReviewer.bot_id as string;
      const reviewerHomeSession = withReviewer.bots.find((b: { id: string }) => b.id === reviewerId).home_session_id as string;

      const waitSession = await (
        await page.request.post(`${server.url}/api/canvases/${canvasId}/sessions`, {
          data: { title: "待排期调研", bot_id: scoutId },
        })
      ).json();
      expect(waitSession.id).toBeTruthy();

      const doneSession = await (
        await page.request.post(`${server.url}/api/canvases/${canvasId}/sessions`, {
          data: { title: "已完成核验", bot_id: scoutId },
        })
      ).json();
      const doneLaunch = await (
        await page.request.post(`${server.url}/api/canvases/${canvasId}/coding/runs`, {
          data: {
            session_id: doneSession.id,
            prompt: "quick done",
            coding_agent: "codex",
            permission_mode: "read-only",
          },
        })
      ).json();
      expect(doneLaunch.run_id).toBeTruthy();
      await expect
        .poll(async () => {
          const detail = await (
            await page.request.get(`${server.url}/api/agent/runs/${doneLaunch.run_id}`)
          ).json();
          return detail.run?.status;
        })
        .toBe("completed");

      await page.goto(server.url);
      await expect(editor).toBeVisible();

      // Open right ResourcePanel and verify 5-state Work Item groups.
      await button("切换资源栏").click();
      const resources = page.locator(".desk-resources");
      await expect(resources.locator('[data-work-group="waiting"]')).toContainText("待排期调研");
      await expect(resources.locator('[data-work-group="done"]')).toContainText("已完成核验");
      await capture("work-items");

      // Foreground completion on Scout (currently visible) MUST auto-ack (zero unread dot).
      await editor.fill("foreground turn");
      await button("运行").click();
      await expect(page.locator(".desk-story")).toContainText("ready done!");
      await expect(page.locator(`[data-bot="${scoutId}"] [data-unread-done="true"]`)).toHaveCount(0);

      // Background completion on Reviewer while user remains on Scout MUST show quiet unread dot.
      expect(
        await page.request.post(`${server.url}/api/canvases/${canvasId}/coding/runs`, {
          data: {
            session_id: reviewerHomeSession,
            prompt: "background review done",
            coding_agent: "codex",
            permission_mode: "read-only",
          },
        }),
      ).toBeOK();
      const reviewerDot = page.locator(`[data-bot="${reviewerId}"] [data-unread-done="true"]`);
      await expect(reviewerDot).toBeVisible({ timeout: 10000 });
      await capture("unread-bg");

      // Clicking Reviewer switches to it and immediately auto-acks its unread dot.
      await page.locator(`[data-bot="${reviewerId}"]`).click();
      await expect(reviewerDot).toHaveCount(0);
      await capture("acked");

      // Collapse side panels and check 320px narrow viewport has 0 px horizontal overflow.
      await button("切换侧栏").click();
      await button("切换资源栏").click();
      await page.setViewportSize({ width: 320, height: 680 });
      await capture("narrow-320");

      expect(errors).toEqual([]);
    } finally {
      server.child.kill();
      await rm(server.root, { recursive: true, force: true, maxRetries: 3 });
    }
  });
}
