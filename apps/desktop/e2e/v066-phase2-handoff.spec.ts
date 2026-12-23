import { expect, test } from "@playwright/test";
import { mkdir, rm, writeFile } from "node:fs/promises";
import { startComposerServer } from "./composerServer";

test("handoff preview, delivery, native model change and one-shot reset", async ({ page, request }) => {
  test.setTimeout(90000);
  page.setDefaultTimeout(9000);
  const { root, repo, url, child } = await startComposerServer();
  const shots = "/tmp/mcv066-p2-shots";
  const errors: string[] = [];
  page.on("pageerror", e => errors.push(e.message));
  const model = page.locator(".desk-main .mc-model").first();
  const editor = page.locator(".desk-main .mc-prompt:visible").first();
  const select = async (query: string, label: string) => {
    await model.click();
    await page.getByRole("textbox", { name: "搜索模型" }).fill(query);
    await page.getByRole("button", { name: label, exact: true }).first().click();
    await expect(model).toHaveAttribute("aria-expanded", "false");
  };
  const send = async (text: string) => {
    await editor.fill(text);
    await editor.press("Enter");
  };
  const capture = async (state: string) => {
    for (const colorScheme of ["dark", "light"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      for (const [width, height] of [[1440, 900], [320, 680]]) {
        const sidebar = page.getByRole("button", { name: "切换侧栏", exact: true });
        if (width === 320) await sidebar.click();
        await page.setViewportSize({ width, height });
        await page.evaluate(() => document.fonts.ready.then(() => true));
        await page.waitForTimeout(350);
        const target = page.locator('[data-context="' + state + '"]').first();
        await expect(target).toBeInViewport();
        if (state === "switch") await expect(page.locator('[data-context="handoff"]').first()).toBeInViewport();
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        console.log(state, colorScheme, width, height, "overflow", overflow, "px");
        expect(overflow).toBe(0);
        await page.screenshot({ path: shots + "/" + state + "-" + colorScheme + "-" + width + ".png", animations: "disabled" });
        if (width === 320) {
          await page.setViewportSize({ width: 1440, height: 900 });
          await sidebar.click();
        }
      }
    }
    await page.setViewportSize({ width: 1440, height: 900 });
  };
  try {
    await mkdir(shots, { recursive: true });
    expect((await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).ok()).toBeTruthy();
    await page.goto(url);
    await expect(model).toContainText("中");
    await send("请概括问候函数的行为");
    await expect(page.locator(".desk-story")).toContainText("返回固定字符串");
    await select("sonnet", "Claude Sonnet");
    await capture("pending");
    await send("请继续检查默认返回值。");
    await expect(page.locator(".desk-story")).toContainText("Claude 完成");
    const divider = page.locator('[data-context="handoff"]').first();
    await expect(divider).toContainText("已将 1 轮上下文交接至 Claude Code");
    await divider.locator("summary").click();
    await expect(divider).toContainText("inline");
    await select("opus", "Opus 4.6");
    await expect(page.locator('[data-context="pending"]')).toHaveCount(0);
    await capture("switch");
    await editor.fill("/clear");
    await page.getByRole("option", { name: /\/clear/ }).click();
    await capture("reset");
    await page.locator('[data-context="reset"] button').click();
    await expect(page.locator('[data-context="reset"]')).toHaveCount(0);
    await send("/clear");
    await expect(page.locator('[data-context="reset"]')).toBeVisible();
    const sent = page.waitForRequest(req => req.url().endsWith("/coding/runs"));
    await send("开启独立检查");
    expect((await sent).postDataJSON().reset_context).toBe(true);
    await expect(page.locator('[data-context="reset"]')).toHaveCount(0);
    await expect(page.getByText("上下文已重置", { exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByText("上下文已重置", { exact: true })).toBeVisible();
    await expect(divider).toContainText("inline");
    await select("astra", "GPT-6.3-Astra");
    await send("ORCA_WAIT");
    await expect(page.locator(".desk-story")).toContainText("运行了 echo");
    await model.click();
    await page.getByRole("textbox", { name: "搜索模型" }).fill("sonnet");
    await page.getByRole("button", { name: /Sonnet/i }).first().click();
    await expect(page.locator('[data-context="pending"]')).toBeVisible();
    await writeFile(root + "/release-orca", "");
    await expect(page.locator(".desk-story")).toContainText("ORCA_DONE");
    expect(errors).toEqual([]);
  } finally {
    child.kill();
    await rm(root, { recursive: true, force: true });
  }
});
