import { expect, test } from "@playwright/test";
import { mkdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import { startComposerServer } from "./composerServer";

test("rewind preview checks the live Git ref and restores a draft with its attachment", async ({ page, request }) => {
  test.setTimeout(90000);
  page.setDefaultTimeout(10000);
  const { root, repo, url, child } = await startComposerServer();
  const shots = "/tmp/mcv066-p3-shots";
  const prompt = "请结合附件检查问候函数的返回值";
  const editor = page.locator(".desk-main .mc-prompt:visible").first();
  const dialog = page.getByRole("dialog", { name: "回退到此消息" });
  const files = dialog.getByRole("button", { name: "同时还原文件改动" });
  const chip = page.locator(".desk-main .mc-att-chip").filter({ hasText: "notes.txt" });
  const errors: string[] = [];
  page.on("pageerror", e => errors.push(e.message));
  const capture = async (name: string) => {
    for (const colorScheme of ["dark", "light"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await page.evaluate(() => document.fonts.ready);
      await page.waitForTimeout(350);
      if (name === "restored") {
        await expect(editor).toContainText(prompt);
        await expect(chip).toBeInViewport();
      } else {
        await expect(dialog).toBeInViewport();
        await expect(dialog).toContainText("将回退 1 轮");
        await expect(dialog.getByRole("button", { name: "仅回退对话保留文件" })).toBeEnabled();
        expect(await dialog.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
      }
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      console.log(name, colorScheme, page.viewportSize(), "overflow", overflow, "px");
      expect(overflow).toBe(0);
      await page.screenshot({ path: shots + "/" + name + "-" + colorScheme + "-" + page.viewportSize()!.width + ".png", animations: "disabled" });
    }
  };
  try {
    await mkdir(shots, { recursive: true });
    expect((await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).ok()).toBeTruthy();
    await page.goto(url);
    await expect(page.locator(".desk-main .mc-model").first()).toContainText("中");
    await editor.fill(prompt);
    await page.locator(".desk-main input[type=file]").first().setInputFiles({
      name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("Please review greet()"),
    });
    await expect(chip).toBeVisible();
    await expect(page.locator(".desk-main .mc-att-chip.is-uploading")).toHaveCount(0);
    await editor.press("Enter");
    await expect(page.locator(".desk-story")).toContainText("done!");
    const rewind = page.getByRole("button", { name: "回滚到此消息" }).last();
    await expect(rewind).toBeVisible();
    const before = await readFile(repo + "/app.py", "utf8");
    await writeFile(repo + "/app.py", "later edit");
    const refs = repo + "/.git/refs/memcanvas/checkpoints";
    const sidebar = page.getByRole("button", { name: "切换侧栏", exact: true });
    for (const [width, height] of [[1440, 900], [320, 680]]) {
      if (width === 320) await sidebar.click();
      await page.setViewportSize({ width, height });
      await rename(refs, refs + "-aside");
      await rewind.click();
      await expect(dialog).toContainText("将回退 1 轮");
      await expect(files).toBeDisabled();
      await capture("disabled");
      await dialog.getByRole("button", { name: "取消" }).click();
      await rename(refs + "-aside", refs);
      await rewind.click();
      await expect(files).toBeEnabled();
      await expect(dialog).toContainText("仓库检查点");
      await capture("enabled");
      if (width === 1440) await dialog.getByRole("button", { name: "取消" }).click();
    }
    await files.click();
    await expect(dialog).not.toBeVisible();
    await expect(editor).toContainText(prompt);
    expect(await readFile(repo + "/app.py", "utf8")).toBe(before);
    await capture("restored");
    await page.setViewportSize({ width: 1440, height: 900 });
    await sidebar.click();
    await capture("restored");
    expect(errors).toEqual([]);
  } finally {
    child.kill();
    await rm(root, { recursive: true, force: true });
  }
});
