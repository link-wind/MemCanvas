import { test, expect, type Locator } from "@playwright/test";
import { mkdir, rm, writeFile } from "node:fs/promises";
import { startComposerServer } from "./composerServer";

const shots = "/tmp/mcv066-p4-shots";

for (const [width, height] of [[1440, 900], [320, 680]]) {
  test(`stream, wrap and folded activity at ${width}×${height}`, async ({ page, request }) => {
    test.setTimeout(70000);
    const { root, repo, url, child } = await startComposerServer();
    const errors: string[] = [];
    const highlighter: string[] = [];
    page.on("request", req => {
      if (req.url().includes("/assets/shikiHighlighter-")) highlighter.push(req.url());
    });
    page.on("pageerror", error => errors.push(error.message));
    const story = page.locator(".desk-story:visible");
    const capture = async (name: string, target: Locator) => {
      for (const colorScheme of ["dark", "light"] as const) {
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await page.evaluate(theme => document.documentElement.dataset.theme = theme, colorScheme);
        await page.evaluate(() => document.fonts.ready);
        await page.mouse.move(4, 4);
        await target.scrollIntoViewIfNeeded();
        await expect(target).toBeInViewport();
        const overflow = await page.evaluate(() => Math.max(document.documentElement.scrollWidth - innerWidth,
          ...Array.from(document.querySelectorAll(".desk-story,.desk-scroll,.chat-message,.mc-markdown,.mc-code-block,.mc-work-log,.mc-chat-pane,.mc-chat-dock"),
            el => el.scrollWidth - el.clientWidth)));
        console.log(name, colorScheme, width, "overflow", overflow, "px");
        expect(overflow).toBe(0);
        await page.screenshot({ path: `${shots}/${name}-${colorScheme}-${width}.png`, animations: "disabled" });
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
      await editor.fill("给出问候函数的 TypeScript 实现，并检查空白输入。");
      await editor.press("Enter");
      const waiting = story.getByText(/等待首字输出/);
      await expect(waiting).toBeVisible();
      await capture("startup", waiting);
      expect(highlighter).toEqual([]);
      await writeFile(root + "/start-answer", "");
      const wrap = story.getByRole("button", { name: "折行" });
      await expect(story.locator(".mc-markdown[data-streaming] .mc-code-line").first()).toContainText("export");
      expect(highlighter).toHaveLength(1);
      expect(highlighter[0]).toMatch(new RegExp("^" + url + "/assets/"));
      await expect(story.locator(".mc-code-line").first().locator("span").first()).toHaveText("export");
      await wrap.click();
      const button = await wrap.elementHandle();
      await expect(wrap).toHaveAttribute("aria-pressed", "true");
      await capture("streaming", wrap);
      await story.locator("p code").first().dblclick();
      expect(await page.evaluate(() => getSelection()?.toString())).toBe("trim()");
      await writeFile(root + "/finish-answer", "");
      const summary = story.getByRole("button", { name: /^已用时 \d+s$/ });
      await expect(summary).toHaveAttribute("aria-expanded", "false");
      await expect(story.locator(".mc-markdown")).toContainText("Hello, World!");
      expect(await button?.evaluate(el => el.isConnected)).toBeTruthy();
      await expect(wrap).toHaveAttribute("aria-pressed", "true");
      expect(await page.evaluate(() => getSelection()?.toString())).toBe("trim()");
      await page.evaluate(() => {
        getSelection()?.removeAllRanges();
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      });
      await capture("collapsed", summary);
      const detail = page.waitForResponse(r => /\/api\/agent\/runs\/[^/?]+$/.test(r.url()));
      await summary.click();
      await detail;
      await expect(story.locator(".mc-tool-run")).toContainText("读取了 1 个文件");
      await expect(story.locator(".mc-reasoning")).toContainText("已思考");
      await page.locator(".desk-scroll:visible").evaluate(el => el.scrollTop = el.scrollHeight);
      await capture("expanded", summary);
      await expect(summary).toHaveAttribute("aria-expanded", "true");
      expect(errors).toEqual([]);
    } finally {
      child.kill();
      await rm(root, { recursive: true, force: true, maxRetries: 3 });
    }
  });
}
