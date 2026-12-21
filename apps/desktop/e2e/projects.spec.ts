import { expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "./engine";

test.use({ empty: true });

test("R4 plain folders, read-only answer adoption and A → B → A", async ({
  page, request, engine: { url, root },
}) => {
  expect((await (await request.get(url + "/api/workspace")).json()).canvas_count).toBe(0);
  await page.goto(url);
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const draft = page.getByRole("textbox", { name: "任务描述", exact: true });
  async function add(name: string) {
    const path = join(root, name);
    await mkdir(path);
    await writeFile(join(path, "policy.txt"), name + " 的规则是保留所有版本。");
    await button("添加项目").click();
    await page.getByLabel("本地项目文件夹").fill(path);
    await button("打开项目").click();
    await expect(button("切换项目")).toContainText(name);
    await expect(button("新建空白画布")).toHaveCount(0);
    await expect(draft).toBeEditable();
  }
  await expect(draft).toBeEditable();
  expect(await (await request.get(url + "/api/canvases")).json()).toHaveLength(1);
  await add("Alpha");
  await draft.fill("R4_FOLDER_READ 请只读分析 policy.txt");
  await button("运行").click();
  await expect(page.locator(".desk-story")).toContainText("Alpha 的规则是保留所有版本");
  await button("采纳为项目记忆").click();
  await expect(page.getByText("已记住 · v1")).toBeVisible();
  await draft.fill("Alpha 未发送");
  await add("Beta");
  await expect(draft).toHaveValue("");
  await expect(page.locator(".desk-story")).not.toContainText("Alpha");
  await draft.fill("Beta 草稿");
  const projects = await (await request.get(url + "/api/projects")).json();
  const [a, b] = projects.slice(-2);
  const get = async (id: string, name: string) =>
    (await request.get(url + "/api/projects/" + id + "/" + name)).json();
  expect((await get(a.id, "memory")).nodes).toMatchObject([{ content: "Alpha 的规则是保留所有版本。" }]);
  expect((await get(b.id, "memory")).nodes).toEqual([]);
  expect((await get(a.id, "sessions"))[0].id).not.toBe((await get(b.id, "sessions"))[0].id);
  await button("切换项目").click();
  await page.getByRole("menuitemradio", { name: /Alpha/ }).click();
  await expect(draft).toHaveValue("Alpha 未发送");
  for (const [width, height] of [[1024, 680], [1440, 900]]) {
    await page.setViewportSize({ width, height });
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await expect(button("切换项目")).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
    }
  }
  await expect(page.locator(".desk-story")).toContainText("Alpha 的规则是保留所有版本");
});

test.describe("R4 v0.5 database copy", () => {
  test.use({ v05: true });
  test("old plan, session and second graph survive migration", async ({ page, request, engine: { url, root } }) => {
    await page.goto(url);
    await page.locator(".desk-work summary").click();
    await expect(page.locator(".desk-work")).toContainText("历史验收计划");
    await page.getByTitle("历史订单会话 · old_chat", { exact: true }).click();
    await expect(page.locator('[data-thread="old_chat"]')).toContainText("旧版交付摘要");
    const [project] = await (await request.get(url + "/api/projects")).json();
    expect((await (await request.get(url + "/api/projects/" + project.id + "/canvases")).json())
      .map((c: { id: string }) => c.id)).toEqual(["cvs_legacy", "other"]);
    const folder = join(root, "Blank");
    await mkdir(folder);
    await page.getByRole("button", { name: "添加项目" }).click();
    await page.getByLabel("本地项目文件夹").fill(folder);
    await page.getByRole("button", { name: "打开项目", exact: true }).click();
    const picker = page.getByRole("button", { name: "切换项目" });
    await expect(picker).toContainText("Blank");
    await expect(page.locator('[data-thread="old_chat"]')).toHaveCount(0);
    await picker.click();
    await page.getByRole("menuitemradio", { name: /^project/ }).click();
    await expect(page.locator('[data-thread="old_chat"]')).toContainText("旧版交付摘要");
  });
});

test("R4 a pending Git command approval stays with its project", async ({
  page, request, engine: { url, root },
}) => {
  const repo = join(root, "GitAlpha");
  execFileSync("git", ["init", "-q", "-b", "main", repo]);
  const registration = await request.post(url + "/api/projects", { data: { root_path: repo } });
  expect(await registration.json()).toMatchObject({ kind: "git" });
  await page.goto(url);
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const select = async (label: string, name: RegExp) => {
    await button(label).click();
    await page.getByRole("menuitemradio", { name }).click();
  };
  const draft = page.getByRole("textbox", { name: "任务描述", exact: true });
  const prompt = page.locator(".desk-question");
  await select("切换项目", /GitAlpha/);
  await expect(button("切换项目")).toContainText("GitAlpha");
  await select("权限", /询问/);
  await draft.fill("检查 Git 状态");
  await button("运行").click();
  await expect(prompt).toContainText("git status --short");
  await select("切换项目", /^project/);
  await expect(button("切换项目")).toContainText("project");
  await expect(draft).toBeEditable();
  await expect(prompt).toHaveCount(0);
  await expect(button("停止")).toHaveCount(0);
  await select("切换项目", /GitAlpha/);
  await expect(prompt).toContainText("git status --short");
  await button("批准").click();
  await expect(prompt).toContainText("选择验证方式");
  await button("本机").click();
  await expect(page.locator(".desk-story")).toContainText("answered done!");
});
