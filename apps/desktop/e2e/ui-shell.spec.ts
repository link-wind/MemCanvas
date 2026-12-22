import { expect } from "@playwright/test";
import { test } from "./engine";

test("v0.61 resizable 3-pane shell, 7 redundancy removals, slim model popover and unified neutral Settings", async ({
  page,
  engine: { url },
}) => {
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(String(err)));
  const button = (name: string) => page.getByRole("button", { name, exact: true });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await page.goto(url);
  await expect(page.locator(".desk-main")).toBeVisible();

  // 1. Redundancy removals verified on initial home screen.
  await expect(page.locator(".desk-resources")).toHaveCount(0);
  await expect(page.locator(".desk-sub")).toHaveCount(0);
  await expect(page.locator(".desk-footer")).toHaveCount(0);
  await expect(page.locator(".desk-side .desk-children")).toHaveCount(0);
  await expect(page.locator(".desk-side > .desk-row", { hasText: "项目记忆" })).toBeVisible();
  await expect(page.locator(".desk-side > .desk-row", { hasText: "文件与 Git" })).toBeVisible();

  // 2. Left seam drag resizes left sidebar, persists across reload, and double-click resets width.
  const leftPanel = page.locator("#left");
  const leftSeam = page.getByRole("separator", { name: "调整左侧栏宽度" });
  await expect(leftSeam).toBeVisible();
  const initialLeft = Math.round((await leftPanel.boundingBox())!.width);
  const seamBox = (await leftSeam.boundingBox())!;
  await page.mouse.move(seamBox.x + seamBox.width / 2, seamBox.y + 120);
  await page.mouse.down();
  await page.mouse.move(seamBox.x + 80, seamBox.y + 120, { steps: 6 });
  await page.mouse.up();
  const widenedLeft = Math.round((await leftPanel.boundingBox())!.width);
  expect(widenedLeft).toBeGreaterThan(initialLeft + 40);

  await page.reload();
  await expect(leftPanel).toBeVisible();
  const persistedLeft = Math.round((await leftPanel.boundingBox())!.width);
  expect(Math.abs(persistedLeft - widenedLeft)).toBeLessThanOrEqual(4);

  const reloadedSeam = (await leftSeam.boundingBox())!;
  await page.mouse.dblclick(reloadedSeam.x + reloadedSeam.width / 2, reloadedSeam.y + 120);
  await expect.poll(async () => Math.round((await leftPanel.boundingBox())!.width)).toBeLessThan(widenedLeft - 30);

  // 3. Right panel opens on demand, shows ONLY Tasks & Files without duplicate Bot avatar, and supports drag + persist.
  await button("切换资源栏").click();
  const resources = page.locator(".desk-resources");
  await expect(resources).toBeVisible();
  await expect(resources.getByRole("button", { name: "任务", exact: true })).toBeVisible();
  await expect(resources.getByRole("button", { name: "文件", exact: true })).toBeVisible();
  await expect(resources.getByRole("button", { name: "连接", exact: true })).toHaveCount(0);
  await expect(resources.getByRole("button", { name: "会话", exact: true })).toHaveCount(0);
  await expect(resources.locator(".desk-owner img")).toHaveCount(0);

  const rightPanel = page.locator("#right");
  const rightSeam = page.getByRole("separator", { name: "调整右侧栏宽度" });
  const initialRight = Math.round((await rightPanel.boundingBox())!.width);
  const rBox = (await rightSeam.boundingBox())!;
  await page.mouse.move(rBox.x + rBox.width / 2, rBox.y + 120);
  await page.mouse.down();
  await page.mouse.move(rBox.x - 70, rBox.y + 120, { steps: 6 });
  await page.mouse.up();
  const widenedRight = Math.round((await rightPanel.boundingBox())!.width);
  expect(widenedRight).toBeGreaterThan(initialRight + 35);

  // Close & reopen right panel: saved pixel width survives toggle!
  await resources.getByRole("button", { name: "切换资源栏" }).click();
  await expect(resources).toHaveCount(0);
  await button("切换资源栏").click();
  await expect(resources).toBeVisible();
  const reopenedRight = Math.round((await rightPanel.boundingBox())!.width);
  expect(Math.abs(reopenedRight - widenedRight)).toBeLessThanOrEqual(4);

  // 4. Canvas auto-hides Bot right panel cleanly.
  await button("项目记忆").click();
  await button("空间图谱").click();
  await expect(page.locator(".desk-linked-canvas .react-flow")).toBeVisible();
  await expect(resources).toHaveCount(0);
  await button("返回对话").click();
  await expect(resources).toBeVisible();

  // 5. One-step custom model selection from search.
  await page.getByRole("button", { name: /^选择模型，/ }).click();
  await expect(button("完成")).toHaveCount(0);
  await expect(page.getByLabel("模型", { exact: true })).toBeHidden();
  await page.getByLabel("搜索模型").fill("private/own");
  await expect(button("使用自定义模型 “private/own”")).toBeVisible();
  await expect(page.locator(".mc-model-menu details")).toHaveCount(0);
  await page.keyboard.press("Escape");

  // 6. Unified neutral Settings surface (no purple-blue shift) + SettingsGroup cards + Base UI Switch.
  const mainSurfaceBg = await page.locator(".desk-main").evaluate((el) => getComputedStyle(el).backgroundColor);
  await button("设置").click();
  await expect(page.locator('[data-slot="settings-group"]').first()).toBeVisible();
  await expect(page.locator('[data-slot="switch"]').first()).toBeVisible();
  const settingsSurfaceBg = await page
    .locator(".prefs-content")
    .evaluate((el) => getComputedStyle(el).backgroundColor);
  expect(settingsSurfaceBg).toBe(mainSurfaceBg);
  await page.keyboard.press("Escape");

  // 7. Zero horizontal overflow in both light & dark themes at 1440x900 and 1024x680.
  for (const theme of ["dark", "light"] as const) {
    await page.evaluate((t) => document.documentElement.setAttribute("data-theme", t), theme);
    for (const [width, height] of [[1440, 900], [1024, 680]]) {
      await page.setViewportSize({ width, height });
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      expect(overflow).toBeLessThanOrEqual(0);
    }
  }
  expect(errors).toEqual([]);
});
