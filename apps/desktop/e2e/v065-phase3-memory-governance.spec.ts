import { expect, test } from "@playwright/test";
import { rm } from "node:fs/promises";
import { join } from "node:path";
import { startComposerServer } from "./composerServer";

for (const theme of ["dark", "light"] as const) {
  test(`tidy, recover and deliver once in ${theme}`, async ({ page, request }) => {
    test.setTimeout(60000);
    const server = await startComposerServer();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    const api = server.url + "/api/canvases/desk";
    const button = (name: string) => page.getByRole("button", { name, exact: true });
    const editor = page.locator(".desk-main .mc-prompt:visible").first();
    const list = page.getByRole("region", { name: "项目记忆清单" });
    const capture = async (name: string) => {
      await page.mouse.move(5, 5);
      expect(await page.evaluate(() => Math.max(...[document.documentElement, ...document.querySelectorAll(
        ".desk-main,.desk-story,.memory-scroll,.memory-list,.memory-inset,.chat-detail",
      )].map(n => n.scrollWidth - n.clientWidth)))).toBe(0);
      if (process.env.MC_CAPTURES) await page.screenshot({
        path: join(process.env.MC_CAPTURES, `phase3-${theme}-${name}.png`), animations: "disabled",
      });
    };
    try {
      page.setDefaultTimeout(10000);
      await page.setViewportSize({ width: theme === "dark" ? 1440 : 1024, height: 900 });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      expect(await request.post(server.url + "/api/workspace/bind-repo", {
        data: { repo_root: server.repo },
      })).toBeOK();
      let rev = 0;
      const seed = async (title: string, content: string, archived = false) => {
        const res = await request.post(api + "/nodes", { data: {
          kind: "decision", expected_rev: rev, title, content, status: archived ? "archived" : "active",
          metadata: { auto_captured: true },
        } });
        expect(res).toBeOK();
        rev = (await res.json()).working_rev;
      };
      await seed("启动顺序", "项目启动后异步加载工作区索引");
      await seed("索引加载策略", "项目启动后异步加载工作区索引。");
      await seed("旧版存储", "我们决定用 app.py 管理缓存。", true);
      await seed("日志保留", "禁止上传本地日志。", true);
      await seed("缓存迁移", "取消 app.py 中的缓存，改用独立服务。");
      await page.goto(server.url);
      await editor.fill("检查工作区状态");
      await button("运行").click();
      await expect(page.locator(".desk-story")).toContainText("done!");
      await button("项目记忆").click();
      await button("整理记忆").click();
      const preview = page.getByRole("region", { name: "整理预览" });
      await expect(preview).toContainText("合并");
      await capture("preview");
      await button("应用整理").click();
      await expect(button("撤销上次整理")).toBeVisible();
      await expect(list.getByText("启动顺序", { exact: false })).toHaveCount(0);
      await capture("applied");
      await button("返回对话").click();
      await button("项目记忆").click();
      await button("撤销上次整理").click();
      await expect(list).toContainText("启动顺序");
      await expect(button("撤销上次整理")).toHaveCount(0);
      await capture("undone");
      await page.getByRole("button", { name: /决策打捞/ }).click();
      const salvage = page.getByRole("region", { name: "决策打捞" });
      await expect(salvage).toContainText("可能已被后续结论替代");
      await capture("salvage");
      await salvage.locator("article").filter({ hasText: "本地日志" }).getByText("忽略").click();
      await expect(salvage).not.toContainText("本地日志");
      await button("原样恢复").click();
      await expect(salvage).toHaveCount(0);
      await expect(list).toContainText("我们决定用 app.py 管理缓存。");
      expect((await (await request.get(api + "/memory/salvage")).json()).candidates).toEqual([]);
      await button("返回对话").click();
      await editor.fill("继续检查缓存");
      await button("运行").click();
      const badge = page.getByRole("button", { name: /已随行同步/ });
      await expect(badge).toHaveAttribute("aria-expanded", "false");
      await expect(page.locator(".desk-story")).not.toContainText("project-memory-updates");
      await capture("collapsed");
      await badge.click();
      await expect(page.locator(".chat-detail")).toContainText("我们决定用 app.py 管理缓存。");
      await capture("expanded");
      await page.reload();
      await expect(badge).toHaveAttribute("aria-expanded", "false");
      expect(errors).toEqual([]);
    } finally {
      server.child.kill();
      await rm(server.root, { recursive: true, force: true, maxRetries: 3 });
    }
  });
}
