import { expect, test } from "@playwright/test";
import { mkdir, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { startComposerServer } from "./composerServer";

for (const theme of ["dark", "light"] as const) {
  test(`host MCP delivery, secret masking and CLI precedence in ${theme}`, async ({ page, request }) => {
    test.setTimeout(60000);
    const server = await startComposerServer();
    const secret = "fixture-mcp-sensitive-value";
    const settings = page.getByRole("region", { name: "宿主机 MCP 服务" });
    const button = (name: string) => page.getByRole("button", { name, exact: true });
    const builtin = settings.getByRole("switch", { name: "memcanvas" });
    const open = async () => {
      await button("设置").click();
      await page.getByRole("tab", { name: "本机 Agent" }).click();
      await expect(builtin).toBeVisible();
    };
    const responses: Promise<string>[] = [];
    const errors: string[] = [];
    page.on("pageerror", e => errors.push(e.message));
    page.on("response", res => {
      if (res.url().includes("/api/mcp-servers")) responses.push(res.text());
    });
    const capture = async (name: string) => {
      await page.mouse.move(4, 4);
      await settings.evaluate(el => el.scrollIntoView({ block: "center" }));
      expect(await page.evaluate(() => Math.max(...[document.documentElement, ...document.querySelectorAll(
        ".prefs-layout,.prefs-content,[data-setting=mcp],[data-setting=mcp] .mc-settings-card,[data-setting=mcp] .prefs-row",
      )].map(n => n.scrollWidth - n.clientWidth)))).toBe(0);
      if (process.env.MC_CAPTURES) await page.screenshot({
        path: join(process.env.MC_CAPTURES, `phase4-${theme}-${name}.png`), animations: "disabled",
      });
    };
    try {
      page.setDefaultTimeout(10000);
      await page.setViewportSize({ width: theme === "dark" ? 1440 : 1024, height: 900 });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await mkdir(join(server.repo, ".codex"));
      await writeFile(join(server.repo, ".codex/config.toml"), '[mcp_servers.memcanvas]\ncommand="own"\n');
      expect(await request.post(server.url + "/api/workspace/bind-repo", {
        data: { repo_root: server.repo },
      })).toBeOK();
      await page.goto(server.url);
      await open();
      await expect(settings.getByText("Codex 自有配置优先")).toBeVisible();
      await expect(builtin).toBeChecked();
      await builtin.click();
      await expect(builtin).not.toBeChecked();
      await button("添加 MCP 服务").click();
      await settings.getByLabel("服务名称").fill("docs-mcp");
      await settings.getByLabel("启动命令").fill("node");
      await settings.getByLabel("参数（每行一个）").fill("docs.js");
      await capture("add");
      await settings.getByLabel("环境变量").fill("TOKEN=" + secret + "\nACCOUNT=fixture");
      await button("保存服务").click();
      await expect(settings).toContainText("2 项密钥已设置");
      await page.reload();
      await open();
      await expect(builtin).not.toBeChecked();
      await expect(settings).toContainText("2 项密钥已设置");
      await expect(settings).toContainText("Codex 自有配置优先");
      await capture("saved");
      await button("编辑").click();
      await expect(settings.getByLabel("环境变量")).toHaveValue("");
      expect(await page.content()).not.toContain(secret);
      await button("取消").click();
      await button("关闭设置").click();
      await page.locator(".desk-main .mc-prompt:visible").first().fill("检查工作区");
      await button("运行").click();
      await expect(page.locator(".desk-story")).toContainText("done!");
      const change = await request.patch(server.url + "/api/mcp-servers/docs-mcp", { data: { enabled: false } });
      expect(change).toBeOK();
      expect(await change.text()).not.toContain(secret);
      await expect(page.getByText(/宿主机 MCP「docs-mcp」已变更/)).toBeVisible();
      await page.locator(".desk-main .mc-prompt:visible").first().fill("继续检查");
      await button("运行").click();
      await expect(page.getByText(/宿主机 MCP「docs-mcp」已变更/)).toHaveCount(0);
      expect(responses.length).toBeGreaterThanOrEqual(4);
      for (const text of await Promise.all(responses)) expect(text).not.toContain(secret);
      expect(errors).toEqual([]);
    } finally {
      server.child.kill();
      await rm(server.root, { recursive: true, force: true, maxRetries: 3 });
    }
  });
}
