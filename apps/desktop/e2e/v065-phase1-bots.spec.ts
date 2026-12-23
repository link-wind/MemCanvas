import { expect, test } from "@playwright/test";
import { mkdir, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { startComposerServer } from "./composerServer";

for (const theme of ["dark", "light"] as const) {
  test(`role editor and explicit bot offers in ${theme}`, async ({ page }) => {
    test.setTimeout(60000);
    const server = await startComposerServer();
    const errors: string[] = [];
    const writes: string[] = [];
    page.on("pageerror", e => errors.push(e.message));
    page.on("request", r => {
      if (r.url().endsWith("/bot-home") && r.postDataJSON()?.action === "create") {
        writes.push(r.postDataJSON().name);
      }
    });
    const button = (name: string) => page.getByRole("button", { name, exact: true });
    const dialog = page.getByRole("dialog");
    const card = page.getByRole("region", { name: "建 Bot 提议" });
    const tabs = page.locator(".desk-tabs");
    const editor = page.locator(".desk-main .mc-prompt:visible").first();
    const bots = page.locator("[data-bot]");
    const capture = async (stage: string) => {
      await page.mouse.move(5, 5);
      const overflow = await page.evaluate(() => {
        const nodes = [document.documentElement, ...document.querySelectorAll(
          "dialog[open], .desk-main, .desk-story, .chat-card, .desk-owner",
        )];
        return Math.max(...nodes.map(n => n.scrollWidth - n.clientWidth));
      });
      expect(overflow).toBe(0);
      if (process.env.MC_CAPTURES) await page.screenshot({
        path: join(process.env.MC_CAPTURES, `phase1-${theme}-${stage}.png`), animations: "disabled",
      });
    };
    try {
      page.setDefaultTimeout(8000);
      await page.setViewportSize({ width: theme === "dark" ? 1440 : 1024, height: 900 });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      const skill = join(server.repo, ".agents", "skills", "review");
      await mkdir(skill, { recursive: true });
      await writeFile(join(skill, "SKILL.md"), "---\nname: review\ndescription: Review code\n---\n");
      expect(await page.request.post(server.url + "/api/workspace/bind-repo", {
        data: { repo_root: server.repo },
      })).toBeOK();
      await page.goto(server.url);
      await expect(editor).toBeVisible();
      await button("新建 Bot").click();
      await button("缺陷排查").click();
      await expect(dialog.getByLabel("名称")).toHaveValue("缺陷排查");
      await expect(dialog.getByLabel("SOUL")).toHaveValue(/复现/);
      await capture("template");
      await button("保存").click();
      await expect(tabs).toContainText("缺陷排查");
      await button("切换资源栏").click();
      await button("编辑 Bot").click();
      await dialog.getByLabel("SOUL").fill("先复现，再核对数据边界。");
      await dialog.getByRole("checkbox", { name: "$review" }).check();
      await button("保存").click();
      await expect(dialog).toHaveCount(0);
      await page.reload();
      await expect(tabs).toContainText("缺陷排查");
      await button("切换资源栏").click();
      await button("编辑 Bot").click();
      await expect(dialog.getByLabel("SOUL")).toHaveValue("先复现，再核对数据边界。");
      await expect(dialog.getByRole("checkbox", { name: "$review" })).toBeChecked();
      await capture("edited");
      await button("取消").click();
      await button("切换资源栏").click();
      const send = async () => {
        await editor.fill("v065-offer");
        await button("运行").click();
        await expect(card).toContainText("边界审查官");
        await expect(card).toContainText("建议只读");
        await expect(page.locator(".desk-story")).not.toContainText("memcanvas-bot-offer");
        await card.scrollIntoViewIfNeeded();
      };
      await send();
      await capture("offer");
      await button("忽略").click();
      await expect(card).toHaveCount(0);
      await page.reload();
      await expect(page.locator(".desk-story")).toContainText("建议安排独立审查");
      await expect(card).toHaveCount(0);
      await expect(bots).toHaveCount(2);
      expect(writes).toEqual(["缺陷排查"]);
      await send();
      await button("创建并切换").click();
      await expect(tabs).toContainText("边界审查官");
      await expect(page.locator(".desk-welcome")).toContainText("只读审查");
      await expect(bots).toHaveCount(3);
      await capture("accepted");
      await bots.filter({ hasText: "缺陷排查" }).click();
      await expect(page.locator(".desk-story")).toContainText("建议安排独立审查");
      await expect(card).toHaveCount(0);
      expect(writes).toEqual(["缺陷排查", "边界审查官"]);
      expect(errors).toEqual([]);
    } finally {
      server.child.kill();
      await rm(server.root, { recursive: true, force: true, maxRetries: 3 });
    }
  });
}
