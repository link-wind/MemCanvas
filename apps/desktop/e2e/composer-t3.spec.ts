import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { startComposerServer } from "./composerServer";

test("T3 composer parity: subtractions, unified picker, cross-CLI search, env bar, shortcuts & multimodal attachments", async ({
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
    const composer = page.locator(".desk-main .mc-prompt:visible").first();
    await expect(composer).toBeVisible();

    // 1. Subtractions: no plain-text plan bar & no empty context usage ring on idle fresh session.
    await composer.fill("普通聊天测试，不弹起草条");
    await expect(page.getByRole("button", { name: "用这段话起草分工" })).toHaveCount(0);
    await expect(page.locator(".desk-chat-refs")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "上下文用量" })).toHaveCount(0);

    // 2. 22px Git branch/worktree env bar + 1-click Local <-> Worktree toggle.
    const envBar = page.locator('[data-slot="composer-env-bar"]');
    await expect(envBar).toContainText("main");
    const locBtn = button("切换工作区模式");
    await expect(locBtn).toContainText("本机工作区");
    await locBtn.click();
    await expect(locBtn).toContainText("隔离工作树");
    await locBtn.click();
    await expect(locBtn).toContainText("本机工作区");

    // 3. Cross-agent selection with Enter, then back through the rail.
    const model = page.locator(".desk-main .mc-model");
    await expect(model).toContainText("中");
    await page.getByRole("button", { name: /^选择模型，/ }).click();
    await page.getByRole("textbox", { name: "搜索模型" }).fill("sonnet");
    await expect(button("Claude Sonnet")).toBeVisible();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("button", { name: /^选择模型，/ })).toContainText(/Claude/);
    await expect(model).toHaveAttribute("aria-expanded", "false");
    await model.click();
    await button("Codex CLI").click();
    await expect(page.locator(".mc-agent-heading")).toHaveText("Codex");
    await expect(page.getByRole("slider")).not.toHaveAttribute("aria-disabled", "true");
    await page.getByRole("textbox", { name: "搜索模型" }).fill("5.4");
    await page.getByRole("button", { name: "GPT-5.4", exact: true }).click();
    await expect(model).toHaveText("GPT-5.4 · 中");
    await expect(model).toHaveAttribute("aria-expanded", "false");
    await model.click();
    const slider = page.getByRole("slider");
    const thumb = slider.locator("[data-effort-thumb]");
    await expect(thumb).toHaveCSS("width", "22px");
    const start = (await thumb.boundingBox())!;
    await page.mouse.move(start.x + 11, start.y + 11);
    await page.mouse.down();
    const track = (await slider.boundingBox())!;
    await page.mouse.move(track.x + track.width + 10, track.y + 14, { steps: 10 });
    await expect(slider).toHaveAttribute("aria-valuetext", "高");
    await expect(model).toContainText("中");
    await page.mouse.up();
    await expect(model).toHaveText("GPT-5.4 · 高");
    await expect(slider).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(composer).toBeFocused();

    // 4. Shift+Tab cycles permission modes.
    await expect(button("权限")).toHaveAttribute("aria-description", "只读");
    await composer.press("Shift+Tab");
    await expect(button("权限")).toHaveAttribute("aria-description", "询问");
    await composer.press("Shift+Tab");
    await expect(button("权限")).toHaveAttribute("aria-description", "自动");
    await composer.press("Shift+Tab");
    await expect(button("权限")).toHaveAttribute("aria-description", "只读");

    // 5. Clean @ memory pill + PNG screenshot paste + >16 KiB large-paste auto-collapse -> real backend passthrough!
    await composer.fill("ORCA_MEDIA 检视截图与日志 @附件");
    await expect(page.getByRole("option", { name: /附件传输约束/ })).toBeVisible();
    await composer.press("Enter");
    await expect(composer.locator('[data-pill="memoryRef"]')).toHaveText("附件传输约束");
    await expect(composer).toHaveText("ORCA_MEDIA 检视截图与日志 附件传输约束");

    // Dispatch real PNG ClipboardEvent paste onto the editor.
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
    const textChip = composer.locator('[data-pill="pastedText"]');
    await expect(textChip).toContainText("Pasted text");
    await textChip.click();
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
    await composer.evaluate(el => {
      (el as HTMLElement & { editor: { commands: { setTextSelection(pos: number): void } } }).editor.commands.setTextSelection(1);
    });
    await expect.poll(() => composer.evaluate(() => getSelection()?.anchorOffset)).toBe(0);
    await composer.press("ArrowUp");
    await expect(composer).toHaveText("ORCA_MEDIA 检视截图与日志 #1");

    await composer.press("ArrowDown");
    await expect(composer).toHaveText("暂存中的草稿");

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
      await expect(model).toBeVisible();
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
    await expect(picker).toHaveText("GPT-6.3-Astra · 中");
    expect(frames.length).toBeGreaterThan(0);
    expect(refreshes).toEqual([]);
    await picker.click();
    await button("Claude Code").click();
    await expect(page.getByText("opus → claude-opus-5-5")).toBeVisible();
    await expect(picker).toHaveText("GPT-6.3-Astra · 中");
    await button("Codex CLI").click();
    await button("更多模型 (2)").click();
    await button("GPT-5.4").click();
    await expect(picker).toHaveText("GPT-5.4 · 中");
    await expect(picker).toHaveAttribute("aria-expanded", "false");
    await picker.click();
    await expect(button("GPT-5.4")).toHaveAttribute("aria-pressed", "true");
    await expect.poll(() => page.evaluate(() =>
      JSON.parse(localStorage.getItem("mc:lastModelChoice:v1") || "{}").lastUsedModels?.codex,
    )).toBe("gpt-5.4");
    await page.reload();
    await expect(picker).toHaveText("GPT-5.4 · 中");
    await picker.click();
    await expect(page.locator(".mc-model-menu")).not.toContainText(/跟随 CLI|CLI 默认/);
    await button("GPT-6.3-Astra").click();
    await expect(picker).toHaveText("GPT-6.3-Astra · 中");
    await page.keyboard.press("Escape");

    for (const colorScheme of ["dark", "light"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      for (const width of [1440, 1024, 320]) {
        if (width === 320) await button("切换侧栏").click();
        await page.setViewportSize({ width, height: width === 1440 ? 900 : 680 });
        if (width === 1440) await expect(button("更多选项")).toHaveCount(0);
        if (width !== 320) await expect.poll(() => picker.locator("span").evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
        await picker.click();
        await expect(button("更多模型 (2)")).toHaveAttribute("aria-expanded", "false");
        await expect(button("GPT-5.4")).toHaveCount(0);
        await geometry(".mc-model-menu", width === 1440 ? "model-picker-1440-" + colorScheme
          : width === 320 && colorScheme === "dark" ? "narrow-320-dark" : undefined);
        await page.keyboard.press("Escape");
        await composer.press("Control+Shift+E");
        await expect(page.getByRole("slider")).toBeFocused();
        await expect(page.locator(".mc-effort-tray")).toHaveCSS("height", "38px");
        await geometry(".mc-effort-tray", width === 1440 ? "effort-menu-1440-" + colorScheme : undefined);
        await page.keyboard.press("Escape");
        await expect(composer).toBeFocused();
        await picker.click();
        await button("会话运行设置…").click();
        await geometry(".mc-runtime", width === 1024 && colorScheme === "dark" ? "runtime-settings-1024-dark" : undefined);
        await button("exec").click();
        await expect(button("exec")).toHaveAttribute("aria-pressed", "true");
        await button("恢复自动").click();
        await expect(button("exec")).toHaveAttribute("aria-pressed", "false");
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

test("v0.64 Portal geometry, concrete effort, branch switching and dirty conflicts", async ({ page, request }) => {
  const { root, repo, url, child } = await startComposerServer();
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const field = page.getByRole("textbox", { name: "任务描述" });
  const model = page.locator(".desk-main .mc-model");
  const popup = page.locator('[data-slot="popover"].mc-float');
  const git = (...args: string[]) => execFileSync("git", ["-C", repo, ...args], { encoding: "utf8" }).trim();
  async function capture(name: string) {
    if (!process.env.MC_CAPTURES) return;
    await page.mouse.move(1, 1);
    await page.screenshot({ path: join(process.env.MC_CAPTURES, name + ".png"), animations: "disabled" });
  }
  async function aboveEditor() {
    await expect(popup).toBeVisible();
    await expect(popup).toBeInViewport({ ratio: 1 });
    const panel = (await popup.boundingBox())!;
    const input = (await field.boundingBox())!;
    expect(Math.max(0, panel.y + panel.height - input.y)).toBe(0);
    expect(await popup.evaluate(el => !!el.closest(".chat-box"))).toBe(false);
  }
  const changes: Record<string, string>[] = [];
  page.on("request", req => {
    if (req.method() === "PATCH" && req.url().includes("/api/agent/sessions/")) changes.push(req.postDataJSON());
  });
  try {
    git("branch", "feat/composer");
    git("branch", "fix/scroll");
    await writeFile(join(repo, "app.py"), "updated\n");
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qam", "update");
    await expect(request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).resolves.toBeOK();
    await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
    await page.goto(url);
    await expect(model).toHaveText("GPT-6.3-Astra · 中");
    await expect(button("更多选项")).toHaveCount(0);
    await button("权限").hover();
    await expect(page.getByRole("tooltip")).toContainText("只读");
    await page.mouse.move(1, 1);
    await expect(page.getByRole("tooltip")).toHaveCount(0);
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await capture("idle-1440-" + colorScheme);
      await field.press("Control+Shift+M");
      await expect(page.getByLabel("搜索模型")).toBeFocused();
      await aboveEditor();
      await capture("switcher-1440-" + colorScheme);
      if (colorScheme === "dark") {
        await button("会话运行设置…").click();
        await aboveEditor();
        await capture("runtime-settings-1440-dark");
        await button("返回模型选择").click();
      }
      await page.keyboard.press("Escape");
      await expect(field).toBeFocused();
    }
    await model.click();
    await expect(popup).toBeVisible();
    await model.click();
    await expect(popup).toHaveCount(0);
    const idleHeight = (await field.boundingBox())!.height;
    await field.fill("检查分支切换\n".repeat(60));
    const sizes = await field.evaluate(el => {
      const pane = el.closest(".mc-chat-pane")!;
      return {
        pane: pane.clientHeight, transcript: pane.querySelector(".mc-transcript")!.clientHeight,
        input: el.clientHeight, scroll: el.scrollHeight,
      };
    });
    expect(sizes.input).toBeGreaterThan(idleHeight);
    expect(sizes.input).toBeLessThan(sizes.scroll);
    expect(sizes.transcript).toBeGreaterThanOrEqual(sizes.pane * 0.4);
    await field.press("Control+Shift+M");
    await aboveEditor();
    await page.keyboard.press("Escape");
    await field.fill("@");
    await aboveEditor();
    await page.keyboard.press("Escape");
    await field.fill("检查分支切换\n保留本地改动");
    await field.press("Control+Shift+A");
    await expect(page.locator(".mc-permissions")).toBeVisible();
    await aboveEditor();
    await page.keyboard.press("Escape");
    await button("切换分支 main").click();
    await expect(button("feat/composer")).toBeEnabled();
    await aboveEditor();
    await capture("branch-picker-1440-dark");
    await page.getByLabel("搜索本地分支").fill("composer");
    await expect(button("fix/scroll")).toHaveCount(0);
    await button("feat/composer").click();
    await expect(button("切换分支 feat/composer")).toBeVisible();
    expect(git("branch", "--show-current")).toBe("feat/composer");
    await writeFile(join(repo, "app.py"), "unsaved\n");
    await button("切换分支 feat/composer").click();
    await expect(popup).toContainText("1 个文件");
    const response = page.waitForResponse(res => res.url().endsWith("/api/repo/git/checkout"));
    await button("main").click();
    expect((await response).status()).toBe(409);
    await expect(popup.getByRole("alert")).toContainText("conflicting local changes");
    expect(git("branch", "--show-current")).toBe("feat/composer");
    await page.keyboard.press("Escape");
    await field.press("Control+Shift+E");
    await page.getByRole("slider").press("ArrowRight");
    await expect(model).toHaveText("GPT-6.3-Astra · 高");
    expect(changes.at(-1)).toMatchObject({ executor: "codex", model: "gpt-6.3-astra", reasoning_effort: "high" });
    await page.keyboard.press("Escape");
    await field.fill("");
    for (const width of [1024, 320]) {
      if (width === 320) await button("切换侧栏").click();
      await page.setViewportSize({ width, height: 680 });
      await model.click();
      await aboveEditor();
      await capture(width === 320 ? "switcher-narrow-320-dark" : "switcher-1024-dark");
      const overflow = await page.evaluate(() => [document.documentElement,
        ...document.querySelectorAll(".chat-bar,.mc-model-menu,.mc-model-pane,.mc-env-bar")]
        .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth).map(el => el.className));
      expect(overflow).toEqual([]);
      await page.keyboard.press("Escape");
    }
    await model.click();
    await page.getByLabel("搜索模型").fill("custom/very-long-local-model-with-an-explicit-version");
    await page.keyboard.press("Enter");
    await expect(model).toHaveAttribute("aria-expanded", "false");
    await model.click();
    await expect(page.getByRole("slider")).toHaveAttribute("aria-disabled", "true");
    await expect(page.locator(".mc-effort-tray")).toHaveCSS("height", "38px");
    await page.keyboard.press("Escape");
    await expect(button("更多选项")).toBeVisible();
    await button("更多选项").click();
    await button("会话运行设置…").click();
    await aboveEditor();
    await page.keyboard.press("Escape");
    await expect(field).toBeFocused();
    expect(await page.locator(".desk-main .chat-bar").evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
  } finally {
    child.kill("SIGTERM");
    await rm(root, { recursive: true, force: true });
  }
});

test("v0.64 Antigravity offline catalog and effort pin a concrete model", async ({ page, request }) => {
  const { root, repo, url, child } = await startComposerServer();
  try {
    await expect(request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).resolves.toBeOK();
    // Only discovery is stubbed. Exercise real PATCH/session persistence without launching a CLI.
    await page.route("**/api/coding-agents", async route => {
      const response = await route.fetch();
      const data = await response.json();
      data.agents = [...data.agents.filter((a: { id: string }) => a.id !== "agy"), {
        id: "agy", name: "Antigravity", available: true, supports_acp: true,
        acp_supported_permissions: ["read-only", "ask", "auto"], acp_supports_model_override: true,
        supports_stream_json: true, supports_model_override: true,
      }];
      await route.fulfill({ response, json: data });
    });
    await page.route("**/api/coding-agents/catalog?*", async route => {
      const response = await route.fetch();
      const data = await response.json();
      const agy = {
        agent_id: "agy", catalog_epoch: data[0].catalog_epoch, revision: 500,
        source: "cached", status: "ready", available: true, supports_custom_model: true,
        models: [{ id: "fixture", label: "Fixture", efforts: ["high", "low"], is_default: true }],
      };
      await route.fulfill({ response, json: [...data, agy] });
    });
    await page.goto(url);
    const model = page.locator(".desk-main .mc-model");
    await model.click();
    await page.getByRole("button", { name: "Antigravity" }).click();
    await page.getByRole("button", { name: "Fixture", exact: true }).click();
    await expect(model).toHaveAccessibleName(/Antigravity.*Fixture/);
    await expect(model).toHaveAttribute("aria-expanded", "false");
    await model.click();
    await expect(page.locator("[data-effort-stop]")).toHaveCount(2);
    const save = page.waitForResponse(r => r.request().method() === "PATCH" && r.url().includes("/api/agent/sessions/"));
    await page.getByRole("slider").press("ArrowRight");
    expect(await (await save).json()).toMatchObject({ executor: "agy", model: "fixture", reasoning_effort: "high" });
    await expect(model).toHaveText("Fixture · 高");
  } finally {
    child.kill("SIGTERM");
    await rm(root, { recursive: true, force: true });
  }
});
