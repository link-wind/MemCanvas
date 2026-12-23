import { test, expect, type Locator } from "@playwright/test";
import { mkdir, rm } from "node:fs/promises";
import { startComposerServer } from "./composerServer";

const shots = "/tmp/mcv066-p5-shots";
for (const [width, height] of [[1440, 900], [320, 680]]) {
  test(`thread reading and rich queue editing at ${width}×${height}`, async ({ page, request }) => {
    test.setTimeout(70000);
    const { root, repo, url, child } = await startComposerServer();
    const errors: string[] = [];
    page.on("pageerror", e => errors.push(e.message));
    const story = page.locator(".desk-story:visible");
    const capture = async (name: string, target: Locator) => {
      for (const theme of ["dark", "light"] as const) {
        await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
        await page.evaluate(value => document.documentElement.dataset.theme = value, theme);
        await page.evaluate(() => document.fonts.ready);
        await expect(target).toBeInViewport();
        const overflow = await page.evaluate(() => Math.max(document.documentElement.scrollWidth - innerWidth,
          ...Array.from(document.querySelectorAll(".mc-chat-pane,.desk-story,.desk-scroll,.chat-message,.mc-chat-dock,.mc-queue-row,.mc-draft-actions,.mc-thread-find,.chat-box,.mc-prompt,.mc-queued-bubble"),
            el => el.scrollWidth - el.clientWidth)));
        console.log(name, theme, width, "overflow", overflow, "px");
        expect(overflow).toBe(0);
        await page.screenshot({ path: `${shots}/${name}-${theme}-${width}.png`, animations: "disabled" });
      }
    };
    try {
      await mkdir(shots, { recursive: true });
      expect(await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).toBeOK();
      await page.goto(url);
      const editor = page.locator(".desk-main .mc-prompt:visible").first();
      await expect(editor).toBeVisible();
      if (width === 320) await page.getByRole("button", { name: "切换侧栏", exact: true }).click();
      await page.setViewportSize({ width, height });
      const checks = ["空白姓名应沿用默认值。", "姓名前后的空格应自动清除。", "保留多语言输入。", "检查已有调用方的兼容性。"];
      await editor.fill("为问候函数添加姓名参数。\n" + Array.from({ length: 19 }, (_, i) =>
        (i + 1) + ". " + checks[i % checks.length]).join("\n") + "\n验收结束");
      await editor.press("Enter");
      const work = story.getByRole("button", { name: /^已用时 \d+s$/ });
      await expect(work).toHaveAttribute("aria-expanded", "false", { timeout: 18000 });
      const fold = story.locator("[data-folded=true]");
      await expect(fold).toHaveCount(1);
      await story.locator("[data-turn-user]").evaluate(el => el.scrollIntoView({ block: "start" }));
      expect(await fold.evaluate(el => getComputedStyle(el).maskImage)).toContain("linear-gradient");
      await capture("folded", fold);
      await story.getByText("展开全部").click();
      const collapse = story.getByRole("button", { name: "收起", exact: true });
      await collapse.scrollIntoViewIfNeeded();
      await capture("expanded", collapse);
      await collapse.click();
      await editor.fill("给出问候函数的 TypeScript 实现，并检查空白输入。");
      await editor.press("Enter");
      await expect(story.getByText(/等待首字输出/)).toBeVisible({ timeout: 15000 });
      const rail = page.locator(".chat-rail:visible");
      await expect(rail.locator("[data-in-view=true]").first()).toBeVisible();
      await expect.poll(() => story.locator("[data-turn-user]").last().evaluate(el =>
        Math.abs(el.getBoundingClientRect().top - el.closest(".desk-scroll")!.getBoundingClientRect().top - 16))).toBeLessThan(3);
      await editor.press("Control+f");
      const find = page.getByRole("textbox", { name: "在对话中查找" });
      await find.fill("再检查空白输入");
      await expect(work).toHaveAttribute("aria-expanded", "true");
      await expect(story.locator(".mc-thought")).toHaveAttribute("aria-hidden", "false");
      await expect.poll(() => page.evaluate(() => CSS.highlights.get("thread-find-current")?.size)).toBe(1);
      await expect(story.locator(".mc-thought")).toBeInViewport();
      await rail.locator("button").first().hover();
      await capture("find", find);
      await find.fill("验收结束");
      await expect(collapse).toBeVisible();
      await find.press("Escape");
      expect(await page.evaluate(() => CSS.highlights.has("thread-find"))).toBe(false);
      await page.mouse.move(1, 1);
      await editor.fill("补充默认姓名的回归测试");
      await editor.press("Enter");
      const bubble = story.locator(".mc-queued-bubble");
      await expect(bubble).toBeVisible();
      await bubble.scrollIntoViewIfNeeded();
      await editor.fill("核对现有测试，再整理一份变更说明。");
      await page.getByText("暂存草稿", { exact: true }).click();
      await expect(editor).toHaveText("");
      await bubble.scrollIntoViewIfNeeded();
      await capture("stash", page.getByText("恢复暂存"));
      await page.getByText("恢复暂存").click();
      await bubble.getByText("编辑").click();
      await expect(editor).toHaveText("补充默认姓名的回归测试");
      await editor.fill("补充默认姓名和纯空格输入的回归测试");
      await bubble.scrollIntoViewIfNeeded();
      await capture("edit", page.getByText("正在编辑排队消息"));
      await page.getByText("保存修改").click();
      await expect(bubble).toContainText("纯空格");
      await expect(editor).toContainText("核对现有测试");
      await editor.evaluate(el => {
        const clipboardData = new DataTransfer();
        clipboardData.setData("text/plain", "sk-" + "placeholder".repeat(3));
        el.dispatchEvent(new ClipboardEvent("paste", { clipboardData, bubbles: true, cancelable: true }));
      });
      await bubble.scrollIntoViewIfNeeded();
      await capture("guard", page.locator(".mc-secret"));
      await page.getByText("清除粘贴内容").click();
      await expect(editor).toHaveText("核对现有测试，再整理一份变更说明。");
      expect(errors).toEqual([]);
    } finally {
      child.kill();
      await rm(root, { recursive: true, force: true, maxRetries: 3 });
    }
  });
}
