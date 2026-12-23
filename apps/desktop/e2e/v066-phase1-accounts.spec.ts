import { expect, test } from "@playwright/test";
import { mkdir, rm } from "node:fs/promises";
import { startComposerServer } from "./composerServer";

test("isolated accounts persist across composer reloads without horizontal overflow", async ({ page, request }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(9_000);
  const { root, repo, url, child } = await startComposerServer();
  const errors: string[] = [];
  page.on("pageerror", err => errors.push(err.message));
  const shots = "/tmp/mcv066-p1-shots";
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const model = page.locator(".desk-main .mc-model").first();
  const accounts = async () => {
    await page.keyboard.press("Control+,");
    await page.getByRole("tab", { name: /账户/ }).click();
    await expect(page.getByText("developer@example.test", { exact: true })).toBeVisible();
  };
  try {
    await mkdir(shots, { recursive: true });
    expect((await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).ok()).toBeTruthy();
    await page.goto(url);
    await expect(model).toBeVisible();
    await accounts();
    await button("添加账户").click();
    await page.getByLabel("账户名称").fill("研发组");
    await button("保存").click();
    await expect(page.getByText("研发组", { exact: true })).toBeVisible();
    await button("重命名").click();
    await page.getByLabel("账户名称").fill("工作账户");
    await button("保存").click();
    await expect(page.getByText("工作账户", { exact: true })).toBeVisible();
    await page.locator(".instance-row").filter({ hasText: "工作账户" }).getByText("刷新用量").click();
    await expect(page.getByText("team@example.test", { exact: false })).toBeVisible();
    await button("返回应用").click();
    await model.click();
    await button("工作账户").click();
    await expect(model).toContainText("工作账户");
    await page.reload();
    await expect(model).toContainText("工作账户");
    for (const colorScheme of ["dark", "light"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      for (const [width, height] of [[1440, 900], [320, 680]]) {
        await page.setViewportSize({ width, height });
        const capture = async (view: string) => {
          await page.evaluate(() => document.fonts.ready.then(() => true));
          await page.waitForTimeout(250);
          const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
          console.log(view, colorScheme, width, height, "overflow", overflow, "px");
          expect(overflow).toBe(0);
          await page.screenshot({ path: shots + "/" + view + "-" + colorScheme + "-" + width + ".png", animations: "disabled" });
        };
        await accounts();
        await expect(page.getByText("team@example.test", { exact: false })).toBeVisible();
        if (width === 320) {
          await page.locator(".account-group:has(.instance-row)").filter({ hasText: "工作账户" })
            .evaluate(el => el.scrollIntoView({ block: "start" }));
        }
        await capture("settings");
        await button("返回应用").click();
        await model.click();
        await expect(button("工作账户")).toHaveAttribute("aria-pressed", "true");
        await expect.poll(async () => (await page.locator(".mc-model-menu").boundingBox())?.width).toBeGreaterThan(270);
        await capture("picker");
        await page.keyboard.press("Escape");
      }
    }
    await model.click();
    await button("系统默认").click();
    await expect(model).toContainText("系统默认");
    await page.keyboard.press("Escape");
    await accounts();
    await button("删除").click();
    await button("确认删除").click();
    await expect(page.getByText("工作账户", { exact: true })).toHaveCount(0);
    expect(errors).toEqual([]);
  } finally {
    child.kill();
    await rm(root, { recursive: true, force: true });
  }
});
