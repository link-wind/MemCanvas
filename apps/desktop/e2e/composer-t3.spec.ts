import { offlineCli } from "./offlineCli";
import { expect, test } from "@playwright/test";
import { execFileSync, spawn } from "node:child_process";
import { mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const desktop = fileURLToPath(new URL("../", import.meta.url));

async function startComposerServer() {
  const root = await mkdtemp(join(await realpath(tmpdir()), "mc-t3-"));
  const dir = join(root, "project");
  const repo = join(root, "repo");
  execFileSync("git", ["init", "-q", "-b", "main", repo]);
  await writeFile(join(repo, "app.py"), "def greet():\n    return 'hello'\n");
  execFileSync("git", ["-C", repo, "add", "app.py"]);
  execFileSync("git", [
    "-C", repo,
    "-c", "user.name=Test",
    "-c", "user.email=test@example.com",
    "commit", "-qm", "Initial",
  ]);
  const child = spawn(
    join(desktop, "../../.venv/bin/python"),
    [
      join(desktop, "e2e/fixtures/bot_server.py"),
      "--dev",
      "--port", "0",
      "--workspace", dir,
      "--workspaces-root", root,
      "--web-dist", process.env.MC_TEST_DIST || join(desktop, "dist"),
      "--parent-pid", String(process.pid),
    ],
    {
      env: {
        ...offlineCli(root, true),
        PATH: process.env.PATH,
        MC_FIXTURE_ROOT: root,
      },
    },
  );
  let log = "";
  child.stderr.on("data", (chunk) => {
    log = (log + chunk).slice(-8000);
  });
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
  return { root, repo, url, child };
}

test("T3 composer parity: subtractions, split pills, cross-CLI search, env bar, shortcuts & multimodal attachments", async ({
  page,
  request,
}) => {
  test.setTimeout(90000);
  page.setDefaultTimeout(10000);
  const { root, repo, url, child } = await startComposerServer();
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(String(err)));

  try {
    expect((await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).ok()).toBeTruthy();
    const canvas = await (await request.get(url + "/api/canvases/desk")).json();
    expect(
      (
        await request.post(url + "/api/canvases/desk/nodes", {
          data: {
            expected_rev: canvas.canvas.working_rev,
            kind: "decision",
            title: "附件传输约束",
            content: "截图与大粘贴自动落盘后传给本机 CLI。",
          },
        })
      ).ok(),
    ).toBeTruthy();

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
    await page.goto(url);
    const button = (name: string) => page.getByRole("button", { name, exact: true });
    const composer = page.locator(".desk-main textarea:visible").first();
    await expect(composer).toBeVisible();

    // 1. Subtractions: no plain-text plan bar & no empty context usage ring on idle fresh session.
    await composer.fill("普通聊天测试，不弹起草条");
    await expect(page.getByRole("button", { name: "用这段话起草分工" })).toHaveCount(0);
    await expect(page.locator(".desk-chat-refs")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "上下文用量" })).toHaveCount(0);

    // 2. 24px Git branch/worktree env bar + 1-click Local <-> Worktree toggle.
    const envBar = page.locator('[data-slot="composer-env-bar"]');
    await expect(envBar).toContainText("main");
    const locBtn = button("切换工作区模式");
    await expect(locBtn).toContainText("本机工作区");
    await locBtn.click();
    await expect(locBtn).toContainText("隔离工作树");
    await locBtn.click();
    await expect(locBtn).toContainText("本机工作区");

    // 3. Split Model & Effort pills + unified cross-CLI search (Codex -> Claude -> Codex via rail).
    await expect(button("思考深度")).toBeVisible();
    await page.getByRole("button", { name: /^选择模型，/ }).click();
    await page.getByRole("textbox", { name: "搜索模型" }).fill("sonnet");
    await button("Claude Code").click();
    await button("Claude Sonnet").click();
    await expect(page.getByRole("button", { name: /^选择模型，/ })).toContainText(/Claude/);
    await expect(composer).toBeFocused();

    await page.getByRole("button", { name: /^选择模型，/ }).click();
    await button("Codex CLI").click();
    await page.getByRole("textbox", { name: "搜索模型" }).fill("5.4");
    await page.getByRole("button", { name: "GPT-5.4", exact: true }).click();
    await button("思考深度").click();
    await page.getByRole("menuitemradio", { name: "高", exact: true }).click();
    await expect(button("思考深度")).toContainText("高");

    // 4. Shift+Tab cycles permission modes.
    await expect(button("权限")).toContainText("只读");
    await composer.press("Shift+Tab");
    await expect(button("权限")).toContainText("询问");
    await composer.press("Shift+Tab");
    await expect(button("权限")).toContainText("自动");
    await composer.press("Shift+Tab");
    await expect(button("权限")).toContainText("只读");

    // 5. Clean @ memory pill + PNG screenshot paste + >16 KiB large-paste auto-collapse -> real backend passthrough!
    await composer.fill("ORCA_MEDIA 检视截图与日志 @附件");
    await expect(page.getByRole("option", { name: /附件传输约束/ })).toBeVisible();
    await composer.press("Enter");
    await expect(page.locator(".mc-pill-bar")).toContainText("决策 · 附件传输约束");
    await expect(composer).toHaveValue("ORCA_MEDIA 检视截图与日志 ");

    // Dispatch real PNG ClipboardEvent paste onto the textarea.
    await composer.evaluate((el) => {
      const pngBytes = Uint8Array.from(
        atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+X2S8AAAAASUVORK5CYII="),
        (c) => c.charCodeAt(0),
      );
      const dt = new DataTransfer();
      dt.items.add(new File([pngBytes], "ui-bug.png", { type: "image/png" }));
      el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
    });
    await expect(page.locator(".mc-pill-bar .mc-att-chip.is-image")).toContainText("ui-bug.png");

    // Dispatch >16 KiB plain-text paste -> auto-collapses into pasted-Nlines.txt attachment chip.
    await composer.evaluate((el) => {
      const dt = new DataTransfer();
      dt.setData("text/plain", "2026-12-22 INFO worker event payload\n".repeat(600));
      el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
    });
    const textChip = page.locator(".mc-pill-bar .mc-att-chip").filter({ hasText: /pasted-\d+lines\.txt/ });
    await expect(textChip).toBeVisible();

    // Click text chip -> inspect preview dialog -> close cleanly.
    await textChip.locator(".mc-att-open").click();
    const preview = page.locator(".mc-att-preview-card");
    await expect(preview).toContainText("worker event payload");
    await preview.getByRole("button", { name: "关闭预览" }).click();
    await expect(preview).toHaveCount(0);

    // Send turn -> backend passes localImage PNG + [User Attachments] to offline Codex App Server!
    await button("运行").click();
    await expect(page.locator(".desk-story")).toContainText(
      "MEDIA_OK images=1 has_pasted_text=True model=gpt-5.4 effort=high",
    );
    await expect(page.locator(".mc-pill-bar")).toHaveCount(0);

    // 6. ArrowUp recalls previous prompt, ArrowDown restores unsent draft.
    await composer.fill("暂存中的草稿");
    await composer.evaluate((el: HTMLTextAreaElement) => el.setSelectionRange(0, 0));
    await composer.press("ArrowUp");
    await expect(composer).toHaveValue("ORCA_MEDIA 检视截图与日志");
    await composer.evaluate((el: HTMLTextAreaElement) => el.setSelectionRange(el.value.length, el.value.length));
    await composer.press("ArrowDown");
    await expect(composer).toHaveValue("暂存中的草稿");

    // 7. Zero horizontal overflow across 1440x900, 1024x680, and 320x680 in dark & light themes.
    for (const colorScheme of ["dark", "light"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await page.evaluate(
        (t) => document.documentElement.setAttribute("data-theme", t),
        colorScheme,
      );
      for (const [width, height] of [[1440, 900], [1024, 680]]) {
        await page.setViewportSize({ width, height });
        const overflow = await page.evaluate(() => ({
          doc: document.documentElement.scrollWidth - innerWidth,
          bar: Array.from(document.querySelectorAll<HTMLElement>(".chat-bar"))
            .filter((el) => el.clientWidth > 0)
            .map((el) => el.scrollWidth - el.clientWidth),
          env: Array.from(document.querySelectorAll<HTMLElement>(".mc-env-bar"))
            .filter((el) => el.clientWidth > 0)
            .map((el) => el.scrollWidth - el.clientWidth),
        }));
        expect(overflow.doc).toBeLessThanOrEqual(0);
        expect(overflow.bar.every((v) => v <= 0)).toBe(true);
        expect(overflow.env.every((v) => v <= 0)).toBe(true);
      }
      await button("切换侧栏").click();
      await page.setViewportSize({ width: 320, height: 680 });
      await expect(button("更多选项")).toBeVisible();
      await expect(page.locator(".desk-main .chat-bar")).toHaveAttribute("data-compact", "true");
      const narrow = await page.evaluate(() => {
        const bar = document.querySelector<HTMLElement>(".desk-main .chat-bar");
        return bar ? bar.scrollWidth - bar.clientWidth : -1;
      });
      expect(narrow).toBe(0);
      await page.setViewportSize({ width: 1440, height: 900 });
      await button("切换侧栏").click();
    }

    expect(errors).toEqual([]);
  } finally {
    child.kill("SIGTERM");
    await rm(root, { recursive: true, force: true });
  }
});

test("v0.63 socket catalog, model rail, effort and runtime settings across themes", async ({ page, request }) => {
  test.setTimeout(60_000);
  const { root, repo, url, child } = await startComposerServer();
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const picker = page.getByRole("button", { name: /^选择模型，Codex CLI/ });
  const composer = page.getByRole("textbox", { name: "任务描述" });
  const frames: string[] = [];
  const refreshes: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(String(error)));
  page.on("websocket", socket => socket.on("framereceived", frame => {
    const data = String(frame.payload);
    if (data.includes("catalog.updated") && data.includes("gpt-6.3-astra")) frames.push(data);
  }));
  page.on("request", req => {
    if (req.url().includes("/catalog/refresh")) refreshes.push(req.url());
  });
  async function geometry(selector: string, shot?: string) {
    const panel = page.locator(selector);
    await expect(panel).toBeVisible();
    await expect(panel).toBeInViewport({ ratio: 1 });
    const overflow = await page.evaluate(() => {
      const elements = [document.documentElement, ...document.querySelectorAll<HTMLElement>(
        ".desk-main .chat-bar, .mc-float, .mc-model-pane, .mc-models, .mc-agent-rail",
      )];
      return elements.filter(el => el.clientWidth && el.scrollWidth > el.clientWidth)
        .map(el => [el.className, el.scrollWidth - el.clientWidth]);
    });
    expect(overflow).toEqual([]);
    if (shot && process.env.MC_CAPTURES) {
      await page.mouse.move(1, 1);
      await page.screenshot({ path: join(process.env.MC_CAPTURES, shot + ".png"), animations: "disabled" });
    }
  }

  try {
    await writeFile(join(root, "hold-catalog"), "");
    await expect(request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).resolves.toBeOK();
    const initial = page.waitForResponse(r => r.url().includes("/coding-agents/catalog?wait_ms=0"));
    await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
    await page.goto(url);
    expect(await (await initial).json()).toContainEqual(expect.objectContaining({ agent_id: "codex", status: "loading" }));
    await expect(picker).toHaveText("加载模型…");
    await rm(join(root, "hold-catalog"));
    await expect(picker).toHaveText("GPT-6.3-Astra · 默认");
    expect(frames.length).toBeGreaterThan(0);
    expect(refreshes).toEqual([]);
    await picker.click();
    await button("Claude Code").click();
    await expect(page.getByText("opus → claude-opus-5-5")).toBeVisible();
    await expect(picker).toHaveText("GPT-6.3-Astra · 默认");
    await button("Codex CLI").click();
    await button("更多模型 (2)").click();
    await button("GPT-5.4").click();
    await expect(picker).toHaveText("GPT-5.4");
    await picker.click();
    await expect(button("GPT-5.4")).toHaveAttribute("aria-pressed", "true");
    await page.getByRole("button", { name: /^跟随 CLI 默认/ }).click();
    await expect(picker).toHaveText("GPT-6.3-Astra · 默认");

    for (const colorScheme of ["dark", "light"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      for (const width of [1440, 1024, 320]) {
        if (width === 320) await button("切换侧栏").click();
        await page.setViewportSize({ width, height: width === 1440 ? 900 : 680 });
        if (width === 320) await expect(page.locator(".desk-main .chat-bar")).toHaveAttribute("data-compact", "true");
        await expect.poll(() => picker.locator("span").evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
        await picker.click();
        await expect(button("更多模型 (2)")).toHaveAttribute("aria-expanded", "false");
        await expect(button("GPT-5.4")).toHaveCount(0);
        await geometry(".mc-model-menu", width === 1440 ? "model-picker-1440-" + colorScheme
          : width === 320 && colorScheme === "dark" ? "narrow-320-dark" : undefined);
        await page.keyboard.press("Escape");
        if (width === 1440) await button("思考深度").click();
        else await composer.press("Control+Shift+E");
        await expect(page.getByRole("menuitemradio", { name: "跟随 CLI" })).toBeFocused();
        await geometry(".mc-effort-menu", width === 1440 ? "effort-menu-1440-" + colorScheme : undefined);
        await page.keyboard.press("Escape");
        await expect(composer).toBeFocused();
        await button("更多选项").click();
        await geometry(".mc-overflow");
        await button("会话运行设置…").click();
        await geometry(".mc-runtime", width === 1024 && colorScheme === "dark" ? "runtime-settings-1024-dark" : undefined);
        await button("协议").click();
        await page.getByRole("menuitemradio", { name: "exec" }).click();
        await expect(button("协议")).toHaveText("exec");
        await button("恢复自动").click();
        await expect(button("协议")).toHaveText("自动");
        await page.keyboard.press("Escape");
      }
      await page.setViewportSize({ width: 1440, height: 900 });
      await button("切换侧栏").click();
    }
    expect(errors).toEqual([]);
  } finally {
    child.kill("SIGTERM");
    await rm(root, { recursive: true, force: true });
  }
});
