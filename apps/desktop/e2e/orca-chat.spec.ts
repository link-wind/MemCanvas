import { offlineCli } from "./offlineCli";
import { expect, test } from "@playwright/test";
import { execFileSync, spawn } from "node:child_process";
import { mkdtemp, realpath, rm, unlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const desktop = fileURLToPath(new URL("../", import.meta.url));

async function startMultiCliServer() {
  const root = await mkdtemp(join(await realpath(tmpdir()), "mc-orca-"));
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

test("Orca composer: inline popovers, @/ menus, queue tray, steer, docked prompt & jump to latest", async ({
  page,
  request,
}) => {
  test.setTimeout(90000);
  page.setDefaultTimeout(10000);
  const { root, repo, url, child } = await startMultiCliServer();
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
            title: "缓存边界规则",
            content: "只在内存缓存会话队列。",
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

    // 1. Inline Agent/Model/Effort popover (zero modal dialog) + refresh + focus return.
    await page.getByRole("button", { name: /^选择模型，/ }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(button("更多模型 (2)")).toBeVisible();
    await page.getByRole("button", { name: /刷新目录/ }).click();
    await button("Codex CLI").click();
    await page.getByRole("textbox", { name: "搜索模型" }).fill("5.4");
    await page.getByRole("button", { name: "GPT-5.4", exact: true }).click();
    const slider = page.getByRole("slider");
    const model = page.locator(".desk-main .mc-model");
    await expect(model).toHaveText("GPT-5.4 · 中");
    await expect(model).toHaveAttribute("aria-expanded", "false");
    await model.click();
    const end = (await slider.locator('[data-effort-stop="high"]').boundingBox())!;
    await page.mouse.click(end.x + 2, end.y + 2);
    await expect(model).toHaveText("GPT-5.4 · 高");
    await expect(slider).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(composer).toBeFocused();

    // 2. Inline @ file/memory mention and / slash command autocomplete (zero modal dialog).
    await composer.fill("参考 @");
    await expect(page.getByRole("listbox", { name: "补全建议" })).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByRole("option", { name: /缓存边界规则/ })).toBeVisible();
    await expect(page.getByRole("option", { name: /app\.py/ })).toBeVisible();
    await composer.press("Enter");
    await expect(page.locator('.mc-prompt [data-pill="memoryRef"]')).toContainText("缓存边界规则");
    await expect(composer).toHaveText("参考 缓存边界规则");
    await composer.fill("/spl");
    await expect(page.getByRole("option", { name: /\/split/ })).toBeVisible();
    await composer.press("Escape");
    await expect(page.getByRole("listbox", { name: "补全建议" })).toHaveCount(0);

    // 3. Docked approval/question card with collapse-to-strip and focus return.
    await button("权限").click();
    await page.getByRole("menuitemradio", { name: /询问/ }).click();
    await page.getByRole("button", { name: /^选择模型，/ }).click();
    await page.getByLabel("搜索模型").fill("normal");
    await button("使用自定义模型 “normal”").click();
    await expect(model).toHaveText("normal");
    await page.keyboard.press("Escape");
    await composer.fill("触发停靠审批");
    await button("运行").click();
    const docked = page.locator(".mc-docked-card.desk-question");
    await expect(docked).toBeVisible();
    await expect(docked).toContainText("git status --short");
    await docked.getByRole("button", { name: "收起查看对话" }).click();
    await expect(docked.getByRole("button", { name: "批准" })).toHaveCount(0);
    await docked.getByRole("button", { name: "展开处理" }).click();
    await docked.getByRole("button", { name: "批准" }).click();
    await expect(docked).toContainText("选择验证方式");
    await docked.getByRole("button", { name: "本机" }).click();
    await expect(docked).toHaveCount(0);
    await expect(composer).toBeFocused();
    await expect(page.locator(".desk-story")).toContainText("ready answered done!");

    // 4. Busy-state queue tray: enqueue 2, edit #1, delete #2, Ctrl+Enter live steer, FIFO auto-dispatch.
    await button("权限").click();
    await page.getByRole("menuitemradio", { name: /只读/ }).click();
    await page.getByRole("button", { name: /^选择模型，/ }).click();
    await button("更多模型 (2)").click();
    await page.getByRole("button", { name: "GPT-5.4", exact: true }).click();
    await expect(model).toHaveText("GPT-5.4 · 高");
    await expect(model).toHaveAttribute("aria-expanded", "false");
    await model.click();
    await expect(slider).toHaveAttribute("aria-valuetext", "高");
    await page.keyboard.press("Escape");

    await composer.fill("ORCA_WAIT 第一轮执行中");
    await button("运行").click();
    await expect(button("停止")).toBeVisible();

    await composer.fill("队列消息一");
    await expect(button("加入队列")).toBeVisible();
    await composer.press("Enter");
    await expect(page.locator(".mc-queue-card")).toContainText("排队中 · 1");
    await composer.fill("队列消息二");
    await composer.press("Enter");
    await expect(page.locator(".mc-queue-card")).toContainText("排队中 · 2");
    const tray = (await page.locator(".mc-queue-card").boundingBox())!;
    const box = (await page.locator(".desk-main .chat-box").boundingBox())!;
    expect(tray.x - box.x).toBe(8);
    expect(tray.y + tray.height - box.y).toBe(8);

    // Edit item 1 inline and delete item 2.
    await page.locator(".mc-queue-row").first().hover();
    await page.locator(".mc-queue-row").first().getByRole("button", { name: "编辑排队消息" }).click();
    const editBox = page.getByRole("textbox", { name: "编辑排队消息" });
    await editBox.fill("队列消息一-已修改");
    await editBox.press("Enter");
    await expect(page.locator(".mc-queue-row").first()).toContainText("队列消息一-已修改");
    await page.locator(".mc-queue-row").nth(1).hover();
    await page.locator(".mc-queue-row").nth(1).getByRole("button", { name: "删除排队消息" }).click();
    await expect(page.locator(".mc-queue-card")).toContainText("排队中 · 1");

    // Live steer while running with Ctrl+Enter.
    await composer.fill("实时补充约束");
    await composer.press("Control+Enter");
    await expect(composer).toHaveText("");

    // Release active turn -> first completes with steered input, queued item auto-dispatches FIFO!
    await writeFile(join(root, "release-orca"), "go");
    await expect(page.locator(".desk-story")).toContainText("steered=实时补充约束");
    await expect(page.locator(".desk-story")).toContainText("effort=high");
    await expect(page.locator(".desk-story")).toContainText("队列消息一-已修改");
    await expect(page.locator(".mc-queue-card")).toHaveCount(0);

    // Expand TurnWorkingStatus to inspect grouped tool details.
    const statusBtn = page.locator(".mc-working-status").last();
    // The queued read-only turn declines the scripted Git approval.
    await expect(statusBtn).toContainText(/运行了 git ✗ · \d+s/);
    await statusBtn.click();
    await expect(page.locator(".mc-tool-line").last()).toContainText("git status --short");

    // 5. Stop running turn -> queue auto-pauses -> Send Now resumes cleanly.
    await unlink(join(root, "release-orca"));
    await composer.fill("ORCA_WAIT 等待被停止");
    await button("运行").click();
    await expect(button("停止")).toBeVisible();
    await composer.fill("暂停后恢复发送");
    await composer.press("Enter");
    await expect(page.locator(".mc-queue-card")).toContainText("排队中 · 1");
    // A pointer click immediately after Queue becomes Stop is intentionally ignored.
    await button("停止").click({ delay: 550 });
    await expect(page.locator(".mc-queue-card")).toContainText("队列已暂停 · 1");
    await expect(page.locator('.mc-working-status[data-status="cancelled"]').first()).toContainText("已停止");
    await writeFile(join(root, "release-orca"), "go");
    await page.locator(".mc-queue-row").first().hover();
    await page.locator(".mc-queue-row").first().getByRole("button", { name: "立即发送" }).click();
    // A dashed queue bubble is visible before dispatch. Wait for the resumed run itself.
    const resumed = page.locator(".desk-story article[data-run]").filter({ hasText: "暂停后恢复发送" });
    await expect(resumed.locator(".mc-working-status").first()).toHaveAttribute("data-status", "completed");
    await expect(page.locator(".mc-queue-card")).toHaveCount(0);

    // 6. Scroll up on long transcript -> JumpToLatestButton appears and scrolls back to bottom.
    await composer.fill("ORCA_LONG 生成长消息");
    await button("运行").click();
    await expect(page.locator(".desk-story")).toContainText("历史段落 34");
    const scroller = page.locator(".desk-scroll").first();
    await scroller.evaluate((el) => {
      el.scrollTop = 0;
      el.dispatchEvent(new Event("scroll"));
    });
    const jumpBtn = page.locator(".mc-jump-latest");
    await expect(jumpBtn).toBeVisible();
    await jumpBtn.click();
    await expect(jumpBtn).toHaveCount(0);

    expect(errors).toEqual([]);
  } finally {
    child.kill("SIGTERM");
    await rm(root, { recursive: true, force: true });
  }
});

test("Mixed-CLI per-Bot defaults, dynamic settings accounts, parallel Codex+Claude & 320/1024/1440 zero overflow", async ({
  page,
  request,
}) => {
  test.setTimeout(90000);
  page.setDefaultTimeout(10000);
  const { root, repo, url, child } = await startMultiCliServer();
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(String(err)));

  try {
    expect((await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).ok()).toBeTruthy();
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
    await page.goto(url);
    const button = (name: string) => page.getByRole("button", { name, exact: true });

    // 1. Create Bot with Claude Code + claude-sonnet-4-6 + high default config.
    await button("新建 Bot").click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("textbox", { name: "名称" }).fill("ClaudeBot");
    await dialog.getByRole("button", { name: "默认执行器" }).click();
    await page.getByRole("menuitemradio", { name: "Claude Code" }).click();
    await dialog.getByRole("button", { name: "默认模型" }).click();
    await page.getByRole("menuitemradio", { name: "Claude Sonnet" }).click();
    await dialog.getByRole("button", { name: "默认推理力度" }).click();
    await page.getByRole("menuitemradio", { name: "high" }).click();
    await button("保存").click();
    await expect(page.locator(".desk-tabs")).toContainText("ClaudeBot");
    await expect(page.getByRole("button", { name: /^选择模型，/ })).toContainText(/Claude/);

    // Send a turn on ClaudeBot and confirm real bidirectional Claude session with --effort high!
    const composer = page.locator(".desk-main .mc-prompt:visible").first();
    await composer.fill("用 Claude 执行审查");
    await button("运行").click();
    await expect(page.locator(".desk-story")).toContainText("Claude 完成 · model=sonnet · effort=high");

    // 2. Settings -> dynamic multi-CLI accounts (Codex / Claude / Gemini) + catalog refresh.
    await page.getByRole("button", { name: /设置/ }).click();
    await page.getByRole("tab", { name: /账户|AI 提供商账户/ }).click();
    await expect(page.getByText("Codex", { exact: true })).toBeVisible();
    await expect(page.getByText("Claude Code", { exact: true })).toBeVisible();
    await expect(page.getByText("Gemini CLI", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "刷新模型目录" }).first().click();
    await page.getByRole("button", { name: "返回应用" }).click();

    // 3. Mixed-CLI parallel coordination: Codex (gpt-5.4 / high) + Claude (claude-sonnet-4-6 / medium).
    const taskRes = await request.post(url + "/api/canvases/desk/tasks", {
      data: {
        goal: "混编 Codex 与 Claude 并行验证",
        max_concurrency: 2,
        items: [
          {
            item_key: "codex_worker",
            title: "Codex 实现",
            prompt: "ORCA_MIX Codex 工作",
            executor: "codex",
            model: "gpt-5.4",
            reasoning_effort: "high",
            permission_mode: "auto",
            execution_location: "worktree",
            allowed_scope: ["codex_mix.txt"],
          },
          {
            item_key: "claude_worker",
            title: "Claude 复核",
            prompt: "ORCA_MIX Claude 工作",
            executor: "claude",
            model: "claude-sonnet-4-6",
            reasoning_effort: "medium",
            permission_mode: "auto",
            execution_location: "worktree",
            allowed_scope: ["claude_mix.txt"],
          },
        ],
      },
    });
    expect(taskRes.ok()).toBeTruthy();
    const task = await taskRes.json();
    expect(task.errors).toEqual([]);
    const confirmed = await request.post(url + `/api/tasks/${task.task.id}/confirm`, {
      data: {
        confirmation_key: "orca-mix-confirm",
        draft_revision: task.revision,
        plan_digest: task.plan_digest,
      },
    });
    expect(confirmed.ok()).toBeTruthy();
    await expect
      .poll(
        async () => {
          const snap = await (await request.get(url + `/api/tasks/${task.task.id}/snapshot`)).json();
          const statuses = snap.attempts.map((a: { status: string }) => a.status);
          return statuses.length === 2 && statuses.every((s: string) => s !== "running" && s !== "pending");
        },
        { timeout: 15000 },
      )
      .toBe(true);
    const snap = await (await request.get(url + `/api/tasks/${task.task.id}/snapshot`)).json();
    const summaries = snap.attempts.map((a: { handoff?: { summary?: string } }) => a.handoff?.summary || "").join("\n");
    expect(summaries).toContain("Codex 混编完成 · model=gpt-5.4 · effort=high");
    expect(summaries).toContain("Claude 完成 · model=claude-sonnet-4-6 · effort=medium");

    // 4. Zero horizontal overflow at 1440x900, 1024x680, AND narrow 320px composer container in light & dark themes.
    for (const colorScheme of ["dark", "light"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      if (colorScheme === "light") {
        await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
      } else {
        await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
      }
      for (const [width, height] of [[1440, 900], [1024, 680]]) {
        await page.setViewportSize({ width, height });
        const check = await page.evaluate(() => ({
          docOverflow: document.documentElement.scrollWidth - innerWidth,
          bars: Array.from(document.querySelectorAll<HTMLElement>(".chat-bar"))
            .filter((el) => el.clientWidth > 0)
            .map((el) => el.scrollWidth - el.clientWidth),
        }));
        expect(check.docOverflow).toBeLessThanOrEqual(0);
        expect(check.bars.every((v) => v <= 0)).toBe(true);
      }
      // Collapse left sidebar (right panel is already collapsed by default) and verify 320px narrow composer has 0px overflow.
      await expect(page.locator(".desk-resources")).toHaveCount(0);
      await button("切换侧栏").click();
      await page.setViewportSize({ width: 320, height: 680 });
      await expect(page.locator(".desk-main .mc-model")).toBeVisible();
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
