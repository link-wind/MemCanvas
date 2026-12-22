import { offlineCli } from "./offlineCli";
import { expect, test } from "@playwright/test";
import { spawn, execFileSync } from "node:child_process";
import { mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { measureDualLoad } from "./dual-load";

const desktop = fileURLToPath(new URL("../", import.meta.url));

for (const width of [1440, 1024])
  test("bot home, two local workers and a question at " + width, async ({ page, request }, info) => {
    const stress = process.env.MC_DUAL_LOAD === "1";
    test.setTimeout(stress ? 150000 : 60000);
    page.setDefaultTimeout(5000);
    const root = await mkdtemp(join(await realpath(tmpdir()), "mc-two-"));
    const dir = join(root, "project");
    const child = spawn(
      join(desktop, "../../.venv/bin/python"),
      [
        join(desktop, "e2e/fixtures/bot_server.py"),
        "--dev",
        "--port",
        "0",
        "--workspace",
        dir,
        "--workspaces-root",
        root,
        "--web-dist",
        process.env.MC_TEST_DIST || join(desktop, "dist"),
        "--parent-pid",
        String(process.pid),
      ],
      {
        env: {
          ...offlineCli(root),
          PATH: process.env.PATH,
          MC_FIXTURE_ROOT: root,
        },
      },
    );
    let log = "";
    child.stderr.on("data", (chunk) => {
      log = (log + chunk).slice(-8000);
    });
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(String(err)));
    const requests: string[] = [];
    page.on("request", (r) => requests.push(new URL(r.url()).pathname));
    const button = (name: string) => page.getByRole("button", { name, exact: true });
    const capture = async (name: string) => {
      if (process.env.MC_CAPTURES)
        await page.screenshot({
          path: join(process.env.MC_CAPTURES, name + width + ".png"),
          animations: "disabled",
        });
    };
    try {
      const url = await new Promise<string>((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error(log)), 12000);
        child.once("exit", () => {
          clearTimeout(timer);
          reject(new Error(log));
        });
        createInterface({ input: child.stdout }).on("line", (line) => {
          if (line.startsWith("{") && JSON.parse(line).event === "ready") {
            clearTimeout(timer);
            resolve("http://127.0.0.1:" + JSON.parse(line).port);
          }
        });
      });
      await page.setViewportSize({ width, height: width === 1440 ? 900 : 680 });
      await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
      await page.goto(url);
      const scout = page.locator("[data-bot]").first();
      const home = page.locator(".desk-main .mc-prompt:visible").first();
      await expect(home).toBeVisible();
      await capture("empty");
      requests.length = 0;
      await page.reload();
      await expect(home).toBeVisible();
      const chunks = requests.filter((u) => u.endsWith(".js"));
      expect(
        chunks.filter((u) => /vendor-flow|vendor-elk|CanvasBoard|RepoPage|RightInspector/.test(u)),
      ).toEqual([]);
      await home.fill("主对话草稿");
      await home.dispatchEvent("keydown", { key: "Enter", isComposing: true });
      await expect(home).toHaveText("主对话草稿");
      await button("引用文件或节点").click();
      await page.getByRole("dialog").getByRole("textbox").fill("没有的文件");
      await expect(page.getByText("没有匹配的记录")).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(home).toHaveText("主对话草稿");
      await button("新建 Bot").click();
      await page.getByRole("dialog").getByRole("textbox", { name: "名称" }).fill("Review");
      await button("保存").click();
      await expect(page.locator(".desk-tabs")).toContainText("Review");
      await button("切换资源栏").click();
      await expect(page.locator(".desk-owner")).toContainText("Review");
      await home.fill("审阅草稿");
      await scout.click();
      await expect(home).toHaveText("主对话草稿");
      await page.locator(".desk-side").getByText("检查界面", { exact: true }).click();
      await home.fill("子会话草稿");
      await button("关闭标签").click();
      await expect(home).toHaveText("主对话草稿");
      await button("编辑 Bot").click();
      const dialog = page.getByRole("dialog");
      const anchor = dialog.getByRole("button", { name: /关联独立会话/ });
      await anchor.focus();
      await page.keyboard.press("Shift+F10");
      await expect(dialog.getByRole("menu")).toBeVisible();
      await page.keyboard.press("ArrowDown");
      await page.keyboard.press("Escape");
      await expect(dialog).toBeVisible();
      await expect(anchor).toBeFocused();
      await anchor.click({ button: "right" });
      await dialog.getByRole("menuitem", { name: "关联独立会话" }).click();
      await expect(dialog.getByText(/检查界面/)).toBeVisible();
      await dialog.getByText(/检查界面/).click();
      await expect(dialog).toHaveCount(0);
      await button("关联独立会话").click();
      await dialog.getByText(/验证交互/).click();
      await expect(page.locator(".desk-resources .desk-group .desk-row")).toHaveCount(2);
      const start = async (session_id: string, prompt: string) => {
        const r = await request.post(url + "/api/canvases/desk/coding/runs", { data: { prompt, session_id, permission_mode: "read-only" } });
        expect(r.ok()).toBeTruthy();
        return (await r.json()).run_id;
      };
      const a = await start("alpha", "持续记录界面的响应时间");
      const b = await start("beta", "验证交互并确认下一步");
      const question = page.locator(".desk-question");
      await expect(question).toHaveCount(1);
      await expect(page.locator(".desk-resources .desk-row").first()).toContainText("验证交互");
      await button("切换侧栏").click();
      await page.keyboard.press("Control+k");
      const search = page.getByRole("searchbox", { name: "搜索" });
      await expect(search).toBeFocused();
      await search.fill("#2");
      const results = page.locator(".desk-side .desk-section .desk-row");
      await expect(results).toHaveCount(1);
      await expect(results).toContainText("验证交互");
      await page.keyboard.press("Escape");
      await expect(search).toHaveValue("");
      await page.locator(".desk-side > button").filter({ hasText: "任务" }).click();
      const choose = async (label: string, name: string) => {
        await button(label).click();
        await page.locator(".desk").getByRole("menuitemradio", { name, exact: true }).click();
      };
      await choose("任务状态", "待回复");
      await expect(results).toHaveCount(1);
      await expect(results).toContainText("验证交互");
      await choose("负责人", "Review");
      await expect(results).toHaveCount(0);
      await choose("负责人", "Scout");
      await expect(results).toHaveCount(1);
      await page.locator(".desk-side > button").filter({ hasText: "任务" }).click();
      await page.locator(".desk-work summary").first().click();
      const task = page.locator(".desk-resources .desk-row").filter({ hasText: "验证交互" });
      await task.click();
      await expect(question).toBeFocused();
      await expect(page.locator(".desk-work").first()).toHaveAttribute("open", "");
      await capture("home");
      await button("添加项目").click();
      await page.getByText("新建空白项目", { exact: true }).click();
      await page.getByRole("textbox", { name: "项目名称" }).fill("other");
      await button("创建").click();
      await expect(page.getByRole("dialog", { name: "切换项目？" })).toContainText("验证交互");
      await button("留在当前项目").click();
      await expect(button("留在当前项目")).toHaveCount(0);
      await page.keyboard.press("Escape");
      await expect(dialog).toHaveCount(0);
      await expect(question).toHaveCount(1);
      await scout.focus();
      await page.keyboard.press("Shift+F10");
      const menu = page.getByRole("menu");
      await expect(menu).toBeVisible();
      await expect(page.locator(".desk").getByRole("menu")).toBeVisible();
      await expect(menu.getByRole("menuitem").first()).toBeFocused();
      await page.keyboard.press("Enter");
      const split = page.locator(".desk-dual");
      await expect(split).toBeVisible();
      const pane = (id: string) =>
        split
          .locator("section")
          .filter({ has: page.locator('[data-thread="' + id + '"]') })
          .first();
      await expect(pane("alpha")).toContainText(/\d{13}/);
      for (const id of ["alpha", "beta"])
        await pane(id)
          .locator(".mc-prompt")
          .last()
          .fill(id + "草稿");
      const handle = split.getByRole("separator");
      const before = await handle.getAttribute("aria-valuenow");
      await handle.press("ArrowRight");
      await expect(handle).not.toHaveAttribute("aria-valuenow", before!);
      await handle.press("Enter");
      await expect(handle).toHaveAttribute("aria-valuenow", before!);
      await capture("split");
      const delays: number[] = [];
      for (let i = 0; i < 20; i++) {
        const tick = performance.now();
        await pane("alpha").locator(".mc-prompt").last().pressSequentially("x");
        delays.push(+(performance.now() - tick).toFixed(2));
      }
      const rss = Number(execFileSync("ps", ["-o", "rss=", "-p", String(child.pid)], { encoding: "utf8" }));
      const heap = await page.evaluate(() => (performance as any).memory.usedJSHeapSize);
      await pane("beta").getByText("继续", { exact: true }).click();
      await pane("beta").getByRole("button", { name: "提交选择" }).click();
      await expect(pane("beta")).toContainText("检查结束");
      await page.keyboard.press("Escape");
      await expect(split).toHaveCount(0);
      await expect(scout).toBeFocused();
      await expect(home).toHaveText("主对话草稿");
      await expect(page.locator(".desk-work").first()).toHaveAttribute("open", "");
      await expect(question).toHaveCount(0);
      await scout.click({ button: "right" });
      await menu.getByText("并排查看").click();
      await expect(pane("beta").locator(".mc-prompt").last()).toHaveText("beta草稿");
      await expect(pane("alpha").locator(".mc-prompt").last()).toHaveText("alpha草稿" + "x".repeat(20));
      await page.keyboard.press("Escape");
      const checkWidth = async (theme: "dark" | "light") => {
        const dimensions = await page.evaluate(() => ({
          theme: getComputedStyle(document.documentElement).colorScheme,
          viewport: innerWidth, scroll: document.documentElement.scrollWidth,
          toolbar: Array.from(document.querySelectorAll<HTMLElement>(".chat-bar"))
            .filter(el => el.clientWidth).map(el => el.scrollWidth - el.clientWidth),
        }));
        console.log(width, theme, dimensions);
        expect(dimensions.theme).toContain(theme);
        expect(dimensions.scroll).toBeLessThanOrEqual(dimensions.viewport);
        expect(dimensions.toolbar).toEqual([0]);
      };
      await checkWidth("dark");
      await button("切换主题").click();
      await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
      await capture("light");
      await checkWidth("light");
      const answers = requests.filter((u) => u.endsWith("/answer"));
      expect(answers).toEqual(["/api/agent/runs/" + b + "/answer"]);
      const subscriptionsBeforeReconnect = [a, b].map(id =>
        requests.filter(u => u.endsWith("/" + id + "/events")).length);
      expect(subscriptionsBeforeReconnect).toEqual([1, 1]);
      await page.context().setOffline(true);
      await page.context().setOffline(false);
      await page.reload();
      await expect(home).toBeVisible();
      await expect(question).toHaveCount(0);
      const history = await (await request.get(url + "/api/canvases/desk/agent/runs")).json();
      expect(history.map((r: { id: string }) => r.id).sort()).toEqual([a, b].sort());
      expect((await request.get(url + "/api/agent/inbox")).ok()).toBeTruthy();
      const recovered = page.locator('[data-run="' + a + '"]');
      await recovered.getByRole("button", { name: /检查界面/ }).click();
      await expect(recovered).toContainText(/\d{13}/);
      await page.locator(".desk-tabs").getByRole("button", { name: "并排查看" }).click();
      const recoveredDraft = pane("alpha").locator(".mc-prompt").last();
      await expect(recoveredDraft).toHaveText("alpha草稿" + "x".repeat(20));
      await recoveredDraft.fill("");
      await split.getByRole("separator").focus();
      await pane("alpha").getByRole("button", { name: "停止", exact: true }).click();
      await expect(pane("alpha").getByRole("button", { name: "停止", exact: true })).toHaveCount(0);
      await page.keyboard.press("Escape");
      await button("切换侧栏").click();
      const topSplit = page.locator(".desk-tabs").getByRole("button", { name: "并排查看" });
      await topSplit.press("Enter");
      await split.getByRole("button", { name: "聚焦" }).last().click();
      // Exercise the Tauri titlebar inset in Chromium without faking the native bridge.
      await page.locator(".desk").evaluate((el) => el.classList.add("desk-mac"));
      await expect(split.locator("section:visible .desk-bar")).toHaveCSS("padding-left", "76px");
      await page.locator(".desk").evaluate((el) => el.classList.remove("desk-mac"));
      await page.keyboard.press("Escape");
      await expect(topSplit).toBeFocused();
      await button("切换侧栏").click();
      await topSplit.click();
      await expect(split).toBeVisible();
      await button("新建独立会话").click();
      await dialog.getByRole("textbox", { name: "名称" }).fill("验证新会话");
      await button("保存").click();
      await expect(split).toHaveCount(0);
      await expect(page.locator('.desk-tab[data-active="true"]')).toContainText("验证新会话");
      await expect(home).toHaveText("");
      await button("关闭标签").click();
      await button("项目记忆").click();
      await button("空间图谱").click();
      await expect(page.locator(".react-flow")).toBeVisible();
      await button("Bot 主页").click();
      await expect(home).toBeVisible();
      expect(errors).toEqual([]);
      const stats = JSON.stringify({ width, chunks, delays, heap, rss, subscriptionsBeforeReconnect });
      await info.attach("metrics", { body: stats, contentType: "application/json" });
      if (process.env.MC_CAPTURES) await writeFile(join(process.env.MC_CAPTURES, width + ".json"), stats);
      if (stress) {
        const metrics = await measureDualLoad({ page, start, root, requests, pid: child.pid!, width });
        await info.attach("dual-load", { body: metrics, contentType: "application/json" });
        if (process.env.MC_CAPTURES)
          await writeFile(join(process.env.MC_CAPTURES, "dual-" + width + ".json"), metrics);
        expect(errors).toEqual([]);
      }
    } catch (e) {
      console.log(errors, log.slice(-1500));
      await capture("failure");
      throw e;
    } finally {
      if (child.exitCode === null) {
        const exit = new Promise((resolve) => child.once("close", resolve));
        child.kill("SIGTERM");
        await exit;
      }
      await rm(root, { recursive: true, force: true });
    }
  });
