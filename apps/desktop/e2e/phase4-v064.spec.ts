import { expect, test, type Page } from "@playwright/test";
import { mkdir, rm } from "node:fs/promises";
import { startComposerServer } from "./composerServer";

const shots = "/tmp/mcv064-p4-shots";
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const editor = (page: Page) => page.locator(".desk-main .mc-prompt:visible").first();
const prompt = "为问候函数添加姓名参数，并检查空白输入。";

async function shot(page: Page, name: string) {
  await mkdir(shots, { recursive: true });
  await page.mouse.move(8, 8);
  await page.screenshot({ path: shots + "/" + name + ".png", animations: "disabled" });
}

async function withDesk(page: Page, run: () => Promise<void>) {
  const server = await startComposerServer();
  const errors: string[] = [];
  page.on("pageerror", e => errors.push(e.message));
  try {
    page.setDefaultTimeout(8000);
    await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
    expect(await page.request.post(server.url + "/api/workspace/bind-repo", {
      data: { repo_root: server.repo },
    })).toBeOK();
    await page.goto(server.url);
    await expect(editor(page)).toBeVisible();
    await run();
    expect(errors).toEqual([]);
  } finally {
    server.child.kill();
    await rm(server.root, { force: true, recursive: true, maxRetries: 3 });
  }
}

test("optimistic delivery preserves the request and restores failed drafts", async ({ page }) => {
  await withDesk(page, async () => {
    const attempts: unknown[] = [];
    let release!: () => void;
    const delayed = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/coding/runs", async route => {
      attempts.push(route.request().postDataJSON());
      if (attempts.length === 1) await delayed;
      if (attempts.length < 4) return route.fulfill({ status: 401, json: { detail: "signed_out" } });
      return route.continue();
    });
    const field = editor(page);
    await field.fill(prompt);
    await button(page, "运行").click();
    await expect(page.locator('[data-delivery="sending"] .desk-user')).toHaveText(prompt);
    release();
    const failed = page.locator('[data-delivery="failed"]');
    await expect(failed).toContainText("重试编辑去登录");
    await expect(field).toHaveText("");
    await shot(page, "optimistic-error-1440-dark");
    await failed.getByText("重试").click();
    await expect.poll(() => attempts.length).toBe(2);
    expect(attempts[1]).toEqual(attempts[0]);
    await field.fill("临时修改");
    await failed.getByText("编辑").click();
    await expect(field).toHaveText(prompt);
    await expect(failed).toHaveCount(0);
    await button(page, "运行").click();
    await failed.getByText("重试").click();
    await expect(page.locator(".mc-markdown")).toContainText("问候函数已更新");
    expect(attempts[3]).toEqual(attempts[2]);
    await expect(page.locator("[data-delivery]")).toHaveCount(0);
  });
});

test("rich scripted transcript, reload, themes, fork and rewind", async ({ page }) => {
  test.setTimeout(70000);
  await withDesk(page, async () => {
    await button(page, "权限").click();
    await page.getByRole("menuitemradio", { name: "询问" }).click();
    await editor(page).fill(prompt);
    await button(page, "运行").click();
    const story = page.locator(".desk-story:visible");
    await expect(story.locator(".mc-reasoning")).toContainText("思考中");
    for (const reload of [false, true]) {
      if (reload) await page.reload();
      await story.getByRole("button", { name: /^已用时/ }).click();
      await expect(story.locator(".mc-reasoning")).toContainText("已思考");
      await expect(story.locator(".mc-tool-run")).toContainText("读取了 1 个文件 · 编辑了 1 个文件 · 运行了 pytest ✓");
      await expect(story.locator(".mc-markdown")).toContainText("三个测试均通过");
      expect((await story.locator(".mc-markdown").innerText()).length).toBeGreaterThan(1500);
      await expect(story.locator(".chat-stat")).toContainText("app.py");
      const user = story.locator(".desk-user");
      await expect(user).toHaveText(prompt);
      expect(await user.evaluate(el => el.getBoundingClientRect().right - el.parentElement!.getBoundingClientRect().right)).toBeCloseTo(0, 0);
      if (!reload) await story.locator(".mc-reasoning button").click();
      await expect(story.locator(".mc-reasoning button")).toHaveAttribute("aria-expanded", "true");
      await expect(story.locator(".mc-thought")).toContainText("空白输入");
      if (!reload) await story.locator(".mc-tool-run > button").click();
      await expect(story.locator(".mc-tool-line")).toHaveCount(3);
      await story.getByLabel("工具输出 Bash").click();
      await expect(story.locator(".mc-tool-run pre")).toContainText("3 passed");
      await story.getByLabel("工具输出 Bash").click();
      await story.locator(".mc-markdown .mc-repo-link").click();
      await expect(page.getByRole("dialog")).toContainText("def greet");
      await page.keyboard.press("Escape");
      await story.locator(".chat-stat").click();
      await expect(story.locator(".mc-hunk")).toContainText("@@");
      await expect(story.locator(".chat-code.add").first()).toBeVisible();
      await expect(story.locator(".chat-code.del").first()).toBeVisible();
      await story.locator(".chat-stat").click();
    }
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({colorScheme, reducedMotion:"reduce"});
      await page.evaluate(t => document.documentElement.setAttribute("data-theme", t), colorScheme);
      for (const [width, height] of [[1440,900],[1024,680],[320,680]]) {
        if (width === 320) await button(page,"切换侧栏").click();
        await page.setViewportSize({width,height});
        await expect.poll(() => page.evaluate(() => Math.max(document.documentElement.scrollWidth - innerWidth,
          ...Array.from(document.querySelectorAll(".mc-chat-pane,.mc-chat-dock,.desk-scroll,.desk-story,.mc-tool-run,.mc-markdown,.chat-message,.chat-diff"),
            el => el.scrollWidth - el.clientWidth)))).toBe(0);
        if (width === 1440) await shot(page, "transcript-rich-1440-" + colorScheme);
        if (width === 320 && colorScheme === "dark") {
          await story.locator(".desk-user").scrollIntoViewIfNeeded();
          await shot(page, "phase4-narrow-320-dark");
        }
      }
      await page.setViewportSize({width:1440,height:900});
      await button(page,"切换侧栏").click();
    }
    const fork = page.waitForResponse(r => r.url().endsWith("/fork"));
    await story.getByLabel("分叉会话").click();
    const sid = (await (await fork).json()).id;
    const stage = page.locator('[data-thread="' + sid + '"]:visible');
    await expect(stage.locator(".desk-user")).toHaveText(prompt);
    await expect(stage.locator(".mc-markdown")).toContainText("三个测试均通过");
    await stage.getByRole("button", { name: /^已用时/ }).click();
    await expect(stage.locator(".mc-tool-run")).toContainText("运行了 pytest");
    await expect(stage.locator(".mc-reasoning")).toContainText("已思考");
    await shot(page, "forked-session-1440-dark");
    await stage.locator(".desk-user").hover();
    await stage.getByLabel("回滚到此消息").click();
    await page.getByRole("button", { name: "仅回退对话保留文件" }).click();
    await expect(stage.locator(".desk-user")).toHaveCount(0);
    await expect(stage.locator(".mc-markdown")).toHaveCount(0);
    await expect(editor(page)).toHaveText(prompt);
  });
});

test("automatic receipt, list-first project memory, forget and restore", async ({ page }) => {
  await withDesk(page, async () => {
    const rule = "默认使用 World 作为空白姓名。";
    await editor(page).fill(prompt + rule);
    await button(page, "运行").click();
    const receipt = button(page, "已自动记住 1 条项目记忆");
    await expect(receipt).toHaveAttribute("aria-expanded", "false");
    await expect(button(page, "采纳为项目记忆")).toHaveCount(0);
    await receipt.click();
    await button(page, "查看项目记忆").click();
    const list = page.getByRole("region", { name: "项目记忆清单" });
    await expect(button(page, "清单")).toHaveAttribute("aria-pressed", "true");
    await expect(list).toContainText(rule);
    await expect(button(page, "画布目录")).toHaveCount(0);
    await shot(page, "memory-list-dark");
    await button(page, "切换侧栏").click();
    await page.setViewportSize({ width: 320, height: 680 });
    await list.getByLabel("添加项目记忆").fill("长文件名".repeat(40));
    expect(await list.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
    await shot(page, "memory-list-320-dark");
    await list.getByLabel("添加项目记忆").press("Escape");
    await page.setViewportSize({ width: 1440, height: 900 });
    await button(page, "切换侧栏").click();
    await list.getByRole("button", { name: "忘记", exact: true }).click();
    await list.getByText(/已忘记 1 条/).click();
    await list.getByRole("button", { name: "恢复" }).click();
    await expect(list.getByRole("button", { name: "图谱查看" })).toBeVisible();
    await button(page, "返回对话").click();
    await expect(receipt).toBeVisible();
    await page.reload();
    await expect(receipt).toHaveAttribute("aria-expanded", "false");
    await receipt.click();
    await button(page, "忘记").click();
    await expect(button(page, "已忘记本轮自动记忆")).toBeVisible();
    await button(page, "撤销").click();
    await expect(receipt).toBeVisible();
    await button(page, "项目记忆").click();
    await expect(list).toContainText(rule);
    await page.emulateMedia({ colorScheme: "light" });
    await shot(page, "memory-list-light");
    await button(page, "图谱查看").click();
    await expect(button(page, "空间图谱")).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(".react-flow__node.selected")).toContainText(rule);
    await button(page, "返回对话").click();
    await button(page, "项目记忆").click();
    await expect(list).toBeVisible();
  });
});
