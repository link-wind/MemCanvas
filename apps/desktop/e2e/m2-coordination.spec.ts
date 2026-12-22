import { expect } from "@playwright/test";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { readFile, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "./engine";

test.setTimeout(90000);

test("M2 acceptance 3.9: empty canvas -> cancel draft -> revise -> parallel -> fail/retry -> handoff", async ({
  page,
  engine: { url },
  request,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await page.goto(url);
  await expect(page.getByLabel("任务描述", { exact: true })).toBeVisible();

  // Verify canvas is completely empty (0 nodes)
  const canvasDetail = await (await request.get(url + "/api/canvases/empty_m2")).json();
  expect(canvasDetail.nodes).toEqual([]);

  // 1. Open new goal workbench from Bot Home
  await page.getByLabel("任务描述", { exact: true }).fill("排查桌面启动延迟并汇总方案\n/plan");
  await page.getByLabel("任务描述", { exact: true }).press("Enter");
  await expect(page.getByLabel("目标描述")).toHaveValue("排查桌面启动延迟并汇总方案");
  await page.getByRole("button", { name: "创建目标草案" }).click();
  await page.getByRole("button", { name: "调整细节" }).click();
  await expect(page.getByRole("heading", { name: "#1 排查桌面启动延迟并汇总方案" })).toBeVisible();

  // 2. Inspect authorization & model processing scope before drafting, then cancel draft 1
  const generate = page.getByRole("button", { name: "只读起草分工" });
  await page.getByLabel("起草模型", { exact: true }).fill("fixture/plan");
  await expect(generate).toBeDisabled();
  await page.getByRole("button", { name: "核对授权与模型范围" }).click();
  await expect(page.getByTestId("draft-preview-disclosure")).toContainText("session_logs");
  await expect(page.getByTestId("draft-preview-disclosure")).toContainText("本机 CLI");
  await expect(generate).toBeEnabled();
  await page.getByRole("button", { name: "取消草案" }).click();
  await expect(page.locator(".coord-head").getByText("已取消草案", {exact: true})).toBeVisible();
  // Zero runs started after cancelling draft 1
  expect(await (await request.get(url + "/api/canvases/empty_m2/agent/runs")).json()).toEqual([]);

  // 3. Author revised plan: A & B parallel read-only, C depends on A and B
  await expect(generate).toBeDisabled();
  await page.getByRole("button", { name: "核对授权与模型范围" }).click();
  await generate.click();
  await expect(page.getByLabel("预期交付")).toHaveValue("Bundle measurements");
  await expect(page.getByLabel("执行模型")).toHaveValue("fixture/plan");
  expect(await (await request.get(url + "/api/canvases/empty_m2/agent/runs")).json()).toEqual([]);
  const addBtn = page.getByRole("button", { name: "添加分工项" });
  await addBtn.click();
  await addBtn.click();

  const rows = page.locator(".coord-item-editor");
  await rows.nth(0).locator("summary").click();
  await rows.nth(0).getByLabel("分工标识").fill("a");
  await rows.nth(0).getByLabel("分工标题").fill("调研 A");
  await rows.nth(0).getByLabel("任务指令").fill("M2_ITEM_A inspect bundle");

  await rows.nth(1).getByLabel("分工标识").fill("b");
  await rows.nth(1).getByLabel("分工标题").fill("调研 B");
  await rows.nth(1).getByLabel("任务指令").fill("M2_ITEM_B inspect sidecar");

  await rows.nth(2).getByLabel("分工标识").fill("c");
  await rows.nth(2).getByLabel("分工标题").fill("汇总 C");
  await rows.nth(2).getByLabel("任务指令").fill("M2_ITEM_C synthesize");
  await rows.nth(2).getByRole("checkbox", { name: /调研 A/ }).check();
  await rows.nth(2).getByRole("checkbox", { name: /调研 B/ }).check();
  await expect(rows.nth(0).getByRole("checkbox", { name: /汇总 C/ })).toBeDisabled();

  await page.getByRole("button", { name: "保存并返回对话" }).click();
  const confirmBtn = page.getByRole("button", { name: "确认并开始" });
  await expect(page.locator(".chat-plan")).toContainText("汇总 C");
  await expect(page.locator(".chat-plan")).toContainText("只读");
  await expect(confirmBtn).toBeEnabled();
  let reviews = 0;
  let retries = 0;
  page.on("request", req => {
    if (req.url().endsWith("/review")) reviews++;
    if (req.url().endsWith("/retry")) retries++;
  });
  let confirmations = 0;
  let lookups = 0;
  page.on("request", req => {
    if (req.url().includes("/confirmations/")) lookups++;
  });
  await page.route("**/api/tasks/*/confirm", async route => {
    confirmations++;
    const response = await route.fetch();
    expect(response.ok()).toBeTruthy();
    await route.abort("failed"); // Drop the acknowledgement after the real server accepted the plan.
  });
  // Drop the first read too. Reopening must check the stored receipt, never replay the POST.
  await page.route("**/api/tasks/*/confirmations/*", route => route.abort("failed"), { times: 1 });
  await confirmBtn.click();
  await expect(page.locator(".chat-receipt")).toContainText("还无法确认派工结果");
  await expect.poll(() => lookups).toBe(1);
  await page.reload();
  await expect(page.locator(".chat-receipt")).toContainText("已找回原派工记录");
  await expect.poll(() => lookups).toBe(2);
  expect(confirmations).toBe(1);

  await page.getByRole("button", { name: "切换资源栏", exact: true }).click();
  await page.locator(".desk-resources .desk-group .desk-row").filter({hasText:"排查桌面启动延迟"}).first().click();
  // 4. A finishes awaiting_verification, B attempt 1 fails, C stays pending
  const rowA = page.locator('[data-plan-item="a"]');
  const rowB = page.locator('[data-plan-item="b"]');
  const rowC = page.locator('[data-plan-item="c"]');

  await expect(rowA).toContainText("待验收");
  await expect(rowB).toContainText("失败");
  await expect(rowC).toContainText("排队中");
  await expect(page.locator(".coord-head")).toContainText("失败");
  await expect(page.locator(".desk-group [aria-pressed=true]")).toContainText("失败");
  if (process.env.MC_CAPTURES) await page.screenshot({path: join(process.env.MC_CAPTURES, "dispatch-recovered.png")});

  const brief = page.getByRole("region", { name: "协调跟进" });
  await expect(brief).toContainText("可只重试这一项");
  await expect(brief).toContainText("「汇总 C」仍在等待「调研 A」、「调研 B」通过验收");
  await brief.getByRole("button", { name: "定位调研 B" }).press("Enter");
  await expect(rowB).toBeFocused();
  await brief.getByText("Agent 复盘", {exact: true}).click();
  await brief.getByRole("button", { name: "预览复盘资料" }).click();
  const payload = brief.getByLabel("将发送的任务资料");
  await expect(payload).toContainText("E2E Evidence A");
  await expect(payload).not.toContainText("M2_ITEM");
  const full = brief.getByText("完整发送资料与工具路径", {exact: true});
  await full.click();
  await expect(brief.locator("pre")).toContainText('"affected"');
  await expect(brief.locator("pre")).not.toContainText("session_id");
  await full.click();
  expect([reviews, retries]).toEqual([0, 0]);
  await page.setViewportSize({width: 1024, height: 680});
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  expect(await brief.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  if (process.env.MC_CAPTURES) await page.screenshot({path: join(process.env.MC_CAPTURES, "review-preview.png")});
  await page.setViewportSize({width: 1440, height: 900});
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await brief.getByRole("button", { name: "确认用 Codex 复盘" }).click();
  await expect(brief).toContainText("仍缺引擎启动测量");
  await expect(brief).toContainText("单独重试引擎测量");
  await expect(rowB).toContainText("尝试 #1");
  await expect(rowC).toContainText("排队中");
  await page.reload(); await page.getByRole("button", { name: "切换资源栏", exact: true }).click();
  await page.locator(".desk-resources .desk-group .desk-row").filter({hasText:"排查桌面启动延迟"}).first().click();
  await expect(brief).toContainText("仍缺引擎启动测量");
  expect([reviews, retries, confirmations]).toEqual([1, 0, 1]);
  if (process.env.MC_CAPTURES) await page.screenshot({path: join(process.env.MC_CAPTURES, "coordinator.png")});

  await page.getByRole("button", {name:"关闭任务标签"}).click();
  await expect(page.getByRole("button", {name:/已复盘分工/})).toContainText("仍缺引擎启动测量");
  await page.getByRole("button", {name:/已复盘分工/}).click();
  await expect(page.locator(".chat-detail")).toContainText("单独重试引擎测量");
  const waiting = page.locator("[data-worker]").filter({hasText:"汇总 C"});
  await waiting.getByRole("button").click();
  await expect(waiting.getByRole("button",{name:/等待验收/})).toHaveCount(2);
  await waiting.getByRole("button", {name:/等待验收 · 调研 B/}).click();
  await expect(rowB).toBeFocused();

  // 5. Retry B -> attempt 2 finishes awaiting_verification
  await rowB.getByRole("button", { name: "定点重试" }).click();
  await expect(rowB).toContainText("尝试 #2");
  await expect(rowB).toContainText("待验收");
  await expect(rowC).toContainText("排队中");

  await expect(brief).not.toContainText("仍缺引擎启动测量");
  await expect(brief).not.toContainText("可只重试这一项");
  await expect(page.locator(".coord-summary summary").filter({hasText: "历史复盘"})).toHaveCount(1);
  await brief.locator("summary").filter({hasText:"分工进展"}).click();
  await expect(brief).toContainText("E2E Evidence B attempt 2");
  await expect(brief).not.toContainText("M2_SIMULATED_B_FAIL");
  await expect(rowA).toContainText("尝试 #1");
  expect([reviews, retries]).toEqual([1, 1]);
  await brief.locator("summary").filter({hasText:"分工进展"}).click();

  // 6. Verify A and B -> C runs ONCE and finishes awaiting_verification
  const note = page.getByLabel("定向消息内容");
  await rowA.getByRole("button", { name: "反馈", exact: true }).click();
  await note.fill("留给 A 的本地草稿");
  await rowB.getByRole("button", { name: "反馈", exact: true }).click();
  await expect(note).toHaveValue("");
  await note.fill("只给 B 第二次尝试的反馈");
  await page.getByRole("button", { name: "记录反馈" }).click();
  await expect(page.locator(".coord-feedback")).toContainText("只给 B 第二次尝试的反馈");
  await expect(page.locator(".coord-feedback")).toContainText("已记录为验收反馈");
  await expect(page.locator(".coord-feedback")).toContainText("调研 B · #2");
  await rowA.getByRole("button", { name: "反馈", exact: true }).click();
  await expect(note).toHaveValue("留给 A 的本地草稿");
  await rowB.getByRole("button", { name: "验收通过" }).click();
  await expect(rowB).toContainText("已验收");
  await expect(rowC).toContainText("排队中");
  await expect(brief).toContainText("仍在等待「调研 A」通过验收");
  await rowA.getByRole("button", { name: "验收通过" }).click();
  await expect(rowA).toContainText("已验收");
  await expect(rowC).toContainText("尝试 #1");
  await expect(rowC).toContainText("待验收");

  await expect(brief).not.toContainText("仍在等待");
  // 7. Inspect C's delivered upstream inputs -> must contain BOTH A and B attempt 2 evidence!
  await rowC.getByRole("button", { name: "证据与输入" }).click();
  const delivered = page.getByTestId("delivered-inputs-panel");
  await expect(delivered).toContainText("E2E Evidence A");
  await expect(delivered).toContainText("E2E Evidence B attempt 2");

  // Verify C -> task completes; canvas still has 0 nodes!
  await rowC.getByRole("button", { name: "验收通过" }).click();
  await expect(rowC).toContainText("已验收");
  await expect(brief).toContainText("3 项分工均已验收");
  expect([reviews, retries, confirmations]).toEqual([1, 1, 1]);
  await expect(page.locator(".coord-event-line").filter({hasText: "全部分工已验收"})).toHaveCount(1);
  await expect(page.locator(".desk-resources .desk-row").filter({hasText: "排查桌面启动延迟"})).toContainText("已完成");
  await page.getByRole("button", {name: "关闭任务标签"}).click();
  const notice = page.locator("[data-task-events] > .chat-line").filter({hasText: "全部分工已验收"});
  await expect(notice).toBeVisible();
  await expect(page.getByLabel("任务描述", { exact: true })).toHaveText("");
  const recap = page.locator("[data-task-events] [data-worker]");
  await expect(recap).toHaveCount(3);
  await expect(recap).toContainText(["调研 A", "调研 B#2", "汇总 C"]);
  await expect(page.locator("[data-task-events] [data-feedback]")).toContainText("只给 B 第二次尝试的反馈");
  await expect(page.locator(".desk-story")).not.toContainText("recorded_review_feedback");
  if (process.env.MC_CAPTURES) await page.screenshot({path: join(process.env.MC_CAPTURES, "coord-home.png")});
  await recap.nth(1).getByRole("button", { name: /调研 B/ }).click();
  await recap.nth(1).getByRole("button", {name:"查看分工"}).click();
  await expect(rowB).toBeFocused();
  await expect(rowB).toContainText("尝试 #2");
  await page.getByRole("button", {name: "关闭任务标签"}).click();
  await notice.click();
  await expect(rowB).toContainText("尝试 #2");
  await expect(page.locator(".coord-feedback")).toHaveCount(1);
  const records = await (await request.get(url + "/api/canvases/empty_m2/agent/runs")).json();
  expect(records).toHaveLength(4);
  const canvasAfter = await (await request.get(url + "/api/canvases/empty_m2")).json();
  expect(canvasAfter.nodes).toEqual([]);
});

test("Bot home reviews parallel worktrees, verifies a replay and adopts task memory", async ({
  page, request, engine: { url, root },
}) => {
  const repo = join(root, "repo");
  execFileSync("git", ["init", "-q", "-b", "main", repo]);
  const git = (...args: string[]) => execFileSync("git", ["-C", repo, ...args], { encoding: "utf8" }).trim();
  git("config", "user.name", "Fixture");
  git("config", "user.email", "fixture@example.invalid");
  await writeFile(join(repo, ".offline-test"), "");
  git("add", ".offline-test");
  git("commit", "-qm", "Initial");
  const bound = await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } });
  expect(bound.ok()).toBeTruthy();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await page.goto(url);
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const row = (key: string) => page.locator('[data-plan-item="' + key + '"]');
  const capture = async (name: string) => {
    if (process.env.MC_CAPTURES) await page.screenshot({ path: join(process.env.MC_CAPTURES, name + ".png") });
  };
  await button("切换资源栏").click(); await button("新建目标分工").click();
  await button("调整细节").click();
  await page.getByLabel("目标描述").fill("缩短 MemCanvas 启动到可输入的时间");
  await button("创建目标草案").click();
  await page.getByLabel("起草模型", { exact: true }).fill("fixture/plan");
  for (const [id, title] of [["a", "延迟加载 PDF 解析器"], ["b", "后台刷新 Git 状态"], ["c", "复核两项交付"]]) {
    await button("添加分工项").click();
    const edit = page.locator(".coord-item-editor").last();
    await edit.getByLabel("分工标识").fill(id);
    await edit.getByLabel("分工标题").fill(title);
    await edit.getByLabel("任务指令").fill(id === "c" ? "M2_ITEM_C synthesize" : title);
    if (id === "c") {
      await edit.getByRole("checkbox", { name: /延迟加载 PDF/ }).check();
      await edit.getByRole("checkbox", { name: /后台刷新 Git/ }).check();
    } else {
      await edit.getByLabel("执行器").selectOption("codex");
      await edit.getByLabel("执行位置").selectOption("worktree");
      await edit.getByLabel("权限模式").selectOption("ask");
      await edit.getByLabel("执行模型").fill("fixture-" + id);
      await edit.getByLabel(/允许范围/).fill("fixture-" + id + ".txt");
    }
  }
  await button("保存草案").click();
  await expect(button("确认并启动 2 项")).toBeEnabled();
  await expect(page.locator(".coord-plan-overview")).toContainText("2 项使用独立工作树");
  await expect(page.locator('[data-draft-item="c"] summary')).toContainText("等待验收 · 延迟加载 PDF 解析器、后台刷新 Git 状态");
  await capture("coord-plan");
  expect(git("worktree", "list", "--porcelain").match(/^worktree /gm)).toHaveLength(1);
  const dispatch = page.waitForResponse(r => r.url().endsWith("/confirm") && r.request().method() === "POST");
  await button("确认并启动 2 项").click();
  const taskURL = url + "/api/tasks/" + (await (await dispatch).json()).task_id;
  for (const key of ["a", "b"]) await expect(row(key)).toContainText("git status --short");
  await expect(page.locator(".coord-event-line").filter({ hasText: "已确认分工" })).toHaveCount(1);
  await expect(page.locator('[data-task-thread="b"]')).toContainText("待审批");
  const pending = page.getByRole("region", {name:"等你处理"});
  await expect(pending.locator("[data-pending]")).toHaveCount(2);
  await expect(page.locator(".coord-head")).toContainText("待审批");
  await expect(page.locator(".desk-owner")).toContainText("2 待处理");
  const follow = page.getByRole("region", {name:"协调跟进"});
  await expect(follow).toContainText("在等你审批");
  await follow.getByRole("button", {name:"定位延迟加载 PDF 解析器"}).click();
  await expect(row("a").locator("[data-interaction]")).toBeFocused();
  await pending.getByRole("button", {name:/后台刷新 Git 状态/}).click();
  await expect(row("b").locator("[data-interaction]")).toBeFocused();
  await capture("pending-approvals");
  await page.locator('[data-task-thread="b"]').click();
  await expect(row("b")).toBeFocused();
  await row("a").getByRole("button", { name: "反馈", exact: true }).click();
  await page.getByLabel("定向消息内容").fill("先保留现有行为");
  await button("记录反馈").click();
  await expect(page.locator(".coord-feedback")).toContainText("未送达运行中的 Agent");
  await page.locator(".coord-body").evaluate(el => { el.scrollTop = 0; });
  await capture("approvals");
  const approvals: string[] = [];
  page.on("request", req => {
    if (req.method() === "POST" && req.url().endsWith("/approve")) {
      approvals.push(req.url() + "#" + req.postDataJSON().approval_id);
    }
  });
  await page.locator(".coord-head").getByRole("button", { name: "并排查看" }).click();
  const panes = page.locator(".desk-dual > section");
  const left = panes.filter({ hasText: "延迟加载 PDF 解析器" });
  const right = panes.filter({ hasText: "后台刷新 Git 状态" });
  await expect(left).toContainText("git status --short");
  await expect(right).toContainText("git status --short");
  await expect(left.locator(".desk-assignment")).toContainText("尝试 #1");
  const original = right.locator(".desk-assignment pre");
  await expect(original).toBeHidden();
  await right.getByText("派工原文与输入").click();
  await expect(original).toBeVisible();
  await expect(original).toContainText("fixture-b.txt");
  await expect(original).not.toContainText("fixture-a.txt");
  await right.getByText("派工原文与输入").click();
  await capture("coord-split");
  await right.getByRole("button", { name: "批准", exact: true }).click();
  await expect(right.locator("[data-inbox]")).toContainText("fixture-b.txt");
  await expect(left.locator("[data-inbox]")).toContainText("git status --short");
  await page.keyboard.press("Escape");
  await expect(row("c")).toContainText("等待前置分工验收");
  await expect(row("b")).not.toContainText("git status --short");
  for (const key of ["a", "b"]) {
    const task = row(key);
    const approval = task.getByRole("button", { name: "批准", exact: true });
    if (key === "a") {
      await approval.evaluate((el: HTMLButtonElement) => { el.click(); el.click(); });
    }
    await expect(task).toContainText("fixture-" + key + ".txt");
    await expect(task).not.toContainText("git status --short");
    await task.getByRole("button", { name: "批准", exact: true }).click();
    await expect(task).toContainText("待验收");
  }
  await expect(pending).toHaveCount(0);
  await expect(page.locator(".desk-owner")).not.toContainText("待处理");
  expect(approvals).toHaveLength(4);
  expect(new Set(approvals).size).toBe(4);

  // A finished worker can still require a human decision. Lose the response, then reconcile it.
  const snap = await (await request.get(taskURL + "/snapshot")).json();
  const first = snap.items[0];
  const decision = await request.post(taskURL + "/decisions", { data: {
    item_id: first.id, attempt_id: first.attempt_id, run_id: first.run_id,
    plan_revision: snap.active_plan.draft_revision, prompt: "是否保留手动重连入口？", options: ["保留", "移除"],
  }});
  expect(decision.ok()).toBeTruthy();
  const decisionId = (await decision.json()).interaction_id;
  await expect(pending.locator("[data-pending]")).toHaveCount(1);
  await expect(follow).toContainText("需要你做决定");
  await follow.getByRole("button", {name:"定位延迟加载 PDF 解析器"}).click();
  await expect(page.locator('[data-interaction="' + decisionId + '"]')).toBeFocused();
  await pending.getByRole("button", {name:/是否保留手动重连入口/}).click();
  await expect(page.locator('[data-interaction="' + decisionId + '"]')).toBeFocused();
  await page.getByRole("radio", { name: "保留", exact:true }).click();
  await expect(row("a").locator(".coord-trace-head")).toContainText("待决策");
  await expect(page.locator(".coord-head")).toContainText("1 项待验收");
  await capture("human-decision");
  let decisions = 0;
  await page.route("**/api/tasks/*/decisions/*/resolve", async route => {
    decisions++;
    expect((await route.fetch()).ok()).toBeTruthy();
    await route.abort("failed");
  });
  await button("确认决策").evaluate((el: HTMLButtonElement) => { el.click(); el.click(); });
  await expect(pending).toHaveCount(0);
  await expect(page.locator("[data-decision]")).toHaveCount(0);
  await expect(page.locator(".desk-owner")).not.toContainText("待处理");
  expect(decisions).toBe(1);
  await expect(follow).toContainText("先审查差异并合入");
  await page.setViewportSize({ width: 1024, height: 680 });
  await page.locator('[data-task-thread="a"]').click();
  await expect(row("a")).toBeFocused();
  await capture("review-1024");
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await expect(page.getByRole("button", { name: "并排查看", exact: true })).toHaveCount(1);
  await capture("light-1024");
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  const workbench = page.locator(".coord-body");
  expect(await workbench.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  await page.setViewportSize({ width: 1440, height: 900 });
  for (const key of ["a", "b"]) {
    await expect(row(key).getByRole("button", { name: "验收通过" })).toBeDisabled();
    await row(key).getByRole("button", { name: "差异与合入" }).click();
    await expect(page.getByTestId("git-attempt")).toContainText("尝试 #1");
    if (key === "a") {
      await button("关联会话分屏").click();
      const stream = page.getByRole("region", { name: "关联执行输出" });
      await expect(stream).toContainText("执行完成");
      await expect(stream).toContainText("仅在需要解析 PDF 时加载解析器");
      await expect(stream).toContainText("延迟加载 PDF 解析器");
      await capture("session-git");
      await button("合回单栏").click();
    }
    await button("选定本地提交").click();
    await page.getByPlaceholder(/本地提交说明/).fill("Update " + key);
    await expect(button("提交选中文件")).toBeDisabled();
    await button("预览选中文件").click();
    await expect(button("提交选中文件")).toBeEnabled();
    if (key === "a") {
      await page.setViewportSize({ width: 1024, height: 680 });
      await expect(page.locator(".desk-side")).toBeVisible();
      await expect(page.locator(".desk-resources")).toHaveCount(0);
      await capture("linked-git");
      await button("返回协作任务").click();
      await expect(row(key)).toBeVisible();
      await page.locator(".desk-tabs").getByRole("button", { name: "文件与 Git", exact: true }).click();
      await button("选定本地提交").click();
      await expect(page.getByPlaceholder(/本地提交说明/)).toHaveValue("Update a");
      await expect(button("提交选中文件")).toBeDisabled();
      await button("预览选中文件").click();
      await page.setViewportSize({ width: 1440, height: 900 });
    }
    await button("提交选中文件").click();
    if (key === "b") {
      await button("生成重放候选").click();
      await expect(button("快进合并")).toBeDisabled();
      await expect(button("确认已复测")).toBeDisabled();
      const checkouts = await (await request.get(url + "/api/checkouts")).json();
      const candidate = checkouts.find((c: { parent_checkout_id?: string }) => c.parent_checkout_id);
      for (const name of ["fixture-a.txt", "fixture-b.txt"]) {
        expect(await readFile(join(candidate.worktree_path, name), "utf8")).toBe("updated\n");
      }
      await page.getByLabel(/复测结果/).fill("候选工作树两份文件均已核对");
      await button("返回协作任务").click();
      await page.locator(".desk-tabs").getByRole("button", { name: "文件与 Git", exact: true }).click();
      await expect(page.getByLabel(/复测结果/)).toHaveValue("候选工作树两份文件均已核对");
      await capture("retest");
      await button("确认已复测").click();
    }
    await button("快进合并").click();
    await expect(button("快进合并")).toHaveCount(0);
    await button("返回协作任务").click();
    await expect(row(key)).toContainText("已合入");
    await expect(row("c")).toContainText("排队中");
    await row(key).getByRole("button", { name: "验收通过" }).click();
    await expect(row(key)).toContainText("已验收");
  }
  await expect(row("c")).toContainText("待验收");
  await row("c").getByRole("button", { name: "证据与输入" }).click();
  await expect(page.getByTestId("delivered-inputs-panel")).toContainText("候选工作树两份文件均已核对");
  await row("c").getByRole("button", { name: "验收通过" }).click();
  await expect(row("c")).toContainText("已验收");
  await button("关闭详情").click();
  await page.locator(".coord-body").evaluate(el => { el.scrollTop = el.scrollHeight; });
  await capture("verified");
  await button("生成记忆候选").click();
  const entries = page.locator("[data-candidate]");
  await expect(entries).toHaveCount(3);
  await entries.first().getByRole("button", { name: "编辑后采纳" }).click();
  await page.getByLabel("记忆标题").fill("启动路径");
  await page.getByLabel("记忆内容").fill("仅在解析 PDF 时加载解析器。");
  await entries.first().getByRole("button", { name: "采纳", exact: true }).click();
  await expect(entries.first()).toContainText("已采纳");
  await button("生成记忆候选").click();
  await expect(entries).toHaveCount(3);
  await capture("memory");
  const detail = await (await request.get(url + "/api/canvases/empty_m2")).json();
  expect(detail.nodes).toHaveLength(1);
  expect(detail.nodes[0].content).toBe("仅在解析 PDF 时加载解析器。");
  expect(git("rev-list", "--count", "HEAD")).toBe("3");
  expect(git("status", "--porcelain")).toBe("");
});

test("P1 inline confirmation, quiet worker Q&A, and one human escalation", async ({
  page, request, engine: {url},
}) => {
  const chunks: string[] = [];
  const confirms: string[] = [];
  page.on("request", req => {
    if (/TaskPlanWorkbench-|vendor-flow-|vendor-elk-|RepoPage-/.test(req.url())) chunks.push(req.url());
    if (req.url().endsWith("/confirm")) confirms.push(req.url());
  });
  const api = url + "/api/canvases/empty_m2";
  const button = (name: string) => page.getByRole("button", {name, exact:true});
  const create = async (model: string) => {
    const response = await request.post(api + "/tasks", {data:{
      goal:"抛异常时保持原订单不变",
      items:[{item_key:"qa", title:"订单测试员", prompt:"检查订单异常", executor:"codex",
        model, permission_mode:"read-only", transport:"app-server"}],
    }});
    await expect(response).toBeOK();
    return url + "/api/tasks/" + (await response.json()).task.id;
  };
  const first = await create("relay-rule");
  await page.goto(url);
  const draft = page.getByLabel("任务描述", {exact:true});
  await expect(button("确认并开始")).toBeEnabled();
  await expect(page.locator(".chat-plan")).toContainText("订单测试员 · codex · 只读");
  // A real composer send is independent of the pending plan.
  await draft.fill("只讨论方案，不派工");
  await page.locator(".chat-send").click();
  await expect(draft).toHaveText("");
  expect(confirms).toEqual([]);
  expect((await (await request.get(first + "/snapshot")).json()).attempts).toEqual([]);
  await button("确认并开始").click();
  await expect(button("确认并开始")).toHaveCount(0);
  const line = page.getByRole("button", {name:/协作问答/});
  await expect(line).toHaveCount(1);
  await expect(line).toHaveAttribute("aria-expanded","false");
  await line.click();
  await expect(page.locator(".chat-detail")).toContainText("已确认规则");
  await expect(page.locator(".chat-detail")).toContainText("抛异常时保持原订单不变");
  await draft.fill("保留草稿");
  await button("引用并纠正").click();
  await expect(draft).toHaveText(/保留草稿[\s\S]*抛异常时保持原订单不变[\s\S]*纠正规则/);
  await expect.poll(async () => (await (await request.get(first + "/snapshot")).json()).items[0].status)
    .toBe("awaiting_verification");
  await expect(page.locator(".desk-request")).toHaveCount(0);
  await page.getByRole("button", {name:/分工进展 · 已验收/}).click();
  await expect(page.locator(".chat-detail").filter({hasText:"订单测试员"})).toContainText("已交付");
  expect((await (await request.get(first + "/snapshot")).json()).pending_decision_count).toBe(0);
  const second = await create("relay-unknown");
  await button("确认并开始").click();
  const decision = page.locator(".desk-story [data-decision]");
  await expect(decision).toContainText("secrets.py");
  const pending = page.locator(".chat-dock .chat-attention");
  await expect(pending).toHaveCount(1);
  await expect(pending).toContainText("1 待处理 · 订单测试员");
  await expect(pending).toContainText("secrets.py");
  await pending.click();
  await expect(page.locator(".desk-story [data-question]")).toBeFocused();
  await button("切换资源栏").click(); await expect(page.locator(".desk-request")).toHaveCount(1);
  expect((await (await request.get(second + "/snapshot")).json()).pending_decision_count).toBe(1);
  await page.reload();
  await expect(decision).toHaveCount(1);
  await button("切换资源栏").click(); await expect(page.locator(".desk-request")).toHaveCount(1);
  await decision.getByLabel("补充说明").fill("不要修改");
  await decision.getByRole("button",{name:"确认决策"}).click();
  await expect(pending).toHaveCount(0);
  await expect(page.locator(".desk-request")).toHaveCount(0);
  await expect.poll(async () => (await (await request.get(second + "/snapshot")).json()).items[0].status)
    .toBe("awaiting_verification");
  expect(chunks).toEqual([]);
  expect(confirms).toHaveLength(2);
});

test("P1 drafting and validation stay inline until Edit details", async ({page, engine:{url}, request}) => {
  const chunks: string[] = [];
  page.on("request", req => { if (/TaskPlanWorkbench-.*\.js/.test(req.url())) chunks.push(req.url()); });
  const button = (name: string) => page.getByRole("button", {name, exact:true});
  await page.goto(url);
  await page.getByLabel("任务描述", {exact:true}).fill("测量启动速度\n/plan");
  await page.getByLabel("任务描述", {exact:true}).press("Enter");
  await button("创建目标草案").click();
  await button("核对授权与模型范围").click();
  await button("只读起草分工").click();
  await expect(button("确认并开始")).toBeEnabled();
  expect(chunks).toEqual([]);
  await button("调整细节").click();
  await expect(page.locator(".coord-workbench")).toBeVisible();
  expect(chunks).toHaveLength(1);
  await button("添加分工项").click();
  const editor = page.locator(".coord-item-editor").last();
  await editor.getByLabel("分工标识").fill("a");
  await editor.getByLabel("任务指令").fill("另一个检查");
  await button("保存草案").click();
  await expect(page.locator(".coord-workbench")).toContainText("存在重复的分工标识");
  await button("关闭任务标签").click();
  await expect(page.locator(".chat-plan")).toContainText("存在重复的分工标识");
  await expect(button("确认并开始")).toBeDisabled();
  expect(await (await request.get(url + "/api/canvases/empty_m2/agent/runs")).json()).toEqual([]);
});

test("P2 worker peek, line references and read-only follow-up after release", async ({
  page,
  request,
  engine: { url, root },
}) => {
  const repo = join(root, "p2-repo");
  const git = (...args: string[]) => execFileSync("git", ["-C", repo, ...args]);
  execFileSync("git", ["init", "-b", "main", repo]);
  await writeFile(join(repo, "README.md"), "fixture\n");
  git("add", ".");
  git("-c", "user.name=Tester", "-c", "user.email=test@example.test", "commit", "-m", "init");
  await expect(await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).toBeOK();
  const canvas = url + "/api/canvases/empty_m2";
  const pause = join(root, "pause-p2");
  await writeFile(pause, "");
  const create = await request.post(canvas + "/tasks", {
    data: {
      goal: "行批注与原会话追问",
      items: [
        {
          item_key: "worker",
          title: "订单测试员",
          prompt: "P2 original",
          executor: "codex",
          model: "p2-native",
          permission_mode: "ask",
          execution_location: "worktree",
          transport: "app-server",
          allowed_scope: ["orders.py"],
        },
      ],
    },
  });
  await expect(create).toBeOK();
  const task = url + "/api/tasks/" + (await create.json()).task.id;
  const snapshot = async () => await (await request.get(task + "/snapshot")).json();
  let queries = 0;
  const heavy: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("/git/diff?run_id=")) queries++;
    if (/TaskPlanWorkbench-|vendor-flow-|vendor-elk-|RepoPage-/.test(r.url())) heavy.push(r.url());
  });
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const layout = async () => {
    for (const width of [1024, 1440])
      for (const colorScheme of ["dark", "light"] as const) {
        await page.setViewportSize({ width, height: width === 1024 ? 680 : 900 });
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await expect
          .poll(() => page.evaluate(() => matchMedia("(prefers-color-scheme: dark)").matches))
          .toBe(colorScheme === "dark");
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
        ).toBeLessThanOrEqual(0);
        const widths = await page
          .locator(".chat-dock, .chat-peek, .chat-patch, .desk-compose")
          .evaluateAll((els) => els.map((el) => el.scrollWidth - el.clientWidth));
        expect(Math.max(...widths)).toBeLessThanOrEqual(0);
      }
  };
  await page.goto(url);
  await expect(button("确认并开始")).toBeEnabled();
  const dock = page.locator(".chat-dock");
  await expect(dock).toHaveCount(0);
  await layout();
  const draft = page.getByLabel("任务描述", { exact: true });
  await draft.fill("保留我的草稿");
  await button("确认并开始").click();
  await expect(dock).toContainText("1 个工作者 · 运行中");
  await expect(page.locator(".chat-dock + .desk-compose")).toBeVisible();
  await layout();
  await dock.getByRole("button").click();
  await expect(page.locator(".chat-peek [data-thread]")).toBeVisible();
  await layout();
  await button("关闭速览").click();
  await expect(page.locator(".chat-peek")).toHaveCount(0);
  await expect(dock.getByRole("button")).toBeFocused();
  await expect(draft).toHaveText("保留我的草稿");
  await button("速览").click();
  await expect(page.locator(".chat-peek")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator(".chat-peek")).toHaveCount(0);
  await rm(pause);
  await expect.poll(async () => (await snapshot()).attempts[0]?.status).toBe("awaiting_verification");
  await expect(dock).toHaveCount(0);
  const original = (await snapshot()).attempts[0];
  await expect(
    await request.post(task + "/items/" + original.item_id + "/verify", { data: { expected_attempt: 1 } }),
  ).toBeOK();
  const verified = (await snapshot()).attempts[0];
  expect(verified.verification_status).toBe("verified");
  const row = page.locator(".chat-stat");
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("orders.py+9-0");
  expect(queries).toBe(0);
  await row.click();
  const line = page.locator(".chat-code").filter({ hasText: "assert key" });
  await expect(line).toBeVisible();
  expect(queries).toBe(1);
  await layout();
  const stage = async () => {
    await line.click();
    await page.getByRole("textbox", { name: "行批注", exact: true }).fill("check key");
    await button("暂存批注").click();
    await page.getByRole("button", { name: /带入输入框/ }).click();
  };
  await stage();
  await button("orders.py:9 ×").click();
  await expect(draft).toHaveText("保留我的草稿");
  await stage();
  const sending = page.waitForRequest(
    (r) => r.method() === "POST" && (r.postData() ?? "").includes("lineTextFingerprint"),
  );
  await button("发送全部批注").click();
  const prompt = (await sending).postDataJSON().prompt;
  expect(prompt).toContain("保留我的草稿");
  expect(JSON.parse(prompt.split("\n").at(-1))[0]).toMatchObject({
    line: 9,
    path: "orders.py",
    side: "add",
    comment: "check key",
    linePreview: "assert key",
    targetAttemptId: original.id,
    targetSessionId: original.session_id,
    lineTextFingerprint: "sha256:" + createHash("sha256").update("assert key").digest("hex"),
  });
  await expect(page.locator(".desk-story")).toContainText("P2 note received");
  await expect(button("orders.py:9 ×")).toHaveCount(0);
  await button("继续追问").click();
  await page.getByLabel("只读追问", { exact: true }).fill("哪一行断言？");
  const follow = page.waitForRequest(
    (r) => r.method() === "POST" && r.url() === task + "/attempts/" + original.id + "/follow-up",
  );
  await button("发送追问").click();
  expect((await follow).postDataJSON()).toMatchObject({
    question: "哪一行断言？",
    mode: "read-only",
    idempotency_key: expect.any(String),
  });
  await expect(page.locator("[data-follow-up]")).toContainText("P2 answer · orders.py:9");
  const after = await snapshot();
  expect(after.attempts).toEqual([verified]);
  expect(after.pending_decision_count).toBe(0);
  expect(after.follow_ups[0].payload).toMatchObject({
    resume_mode: "native",
    session_id: original.session_id,
    follow_up_of_attempt_id: original.id,
    read_only: true,
  });
  const runId = after.follow_ups[0].payload.follow_up_run_id;
  const { run } = await (await request.get(url + "/api/agent/runs/" + runId)).json();
  expect(run).toMatchObject({
    session_id: original.session_id,
    follow_up_of_attempt_id: original.id,
    config: { permission_mode: "read-only" },
  });
  await page.reload();
  const event = page.locator('[data-follow-up="' + original.id + '"]');
  await expect(event).toContainText("哪一行断言？");
  await expect(event).toContainText("P2 answer · orders.py:9");
  await expect(dock).toHaveCount(0);
  expect(queries).toBe(1);
  expect(heavy).toEqual([]);
  await row.click();
  await line.click();
  await page.getByRole("textbox", { name: "行批注", exact: true }).fill("check key");
  await button("暂存批注").click();
  await button("发送当前文件批注").click();
  await expect(event).toHaveCount(2);
  await expect(event.last()).toContainText("P2 answer · orders.py:9");
  const latest = await snapshot();
  expect(latest.follow_ups[1].evidence_refs).toEqual([
    {
      path: "orders.py",
      line: 9,
      side: "add",
      lineTextFingerprint: "sha256:" + createHash("sha256").update("assert key").digest("hex"),
    },
  ]);
  expect(latest.attempts).toEqual([verified]);
  expect(latest.pending_decision_count).toBe(0);
});

test("P2 direct reply truncates large patches and opens Git review only on demand", async ({
  page,
  request,
  engine: { url, root },
}) => {
  const repo = join(root, "direct");
  execFileSync("git", ["init", "-b", "main", repo]);
  execFileSync("git", [
    "-C",
    repo,
    "-c",
    "user.name=Tester",
    "-c",
    "user.email=test@example.test",
    "commit",
    "--allow-empty",
    "-m",
    "init",
  ]);
  await expect(await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).toBeOK();
  const chunks: string[] = [];
  page.on("request", (r) => {
    if (/RepoPage-.*\.js/.test(r.url())) chunks.push(r.url());
  });
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  await page.goto(url);
  await button("权限").click();
  await page.getByRole("menuitemradio", { name: "询问" }).click();
  await page.getByRole("button", { name: /^选择模型，/ }).click();
  await page.getByLabel("搜索模型").fill("p2-large"); await button("使用自定义模型 “p2-large”").click();
  const draft = page.getByLabel("任务描述", { exact: true });
  await draft.fill("P2 original");
  await button("运行").click();
  const reply = page.locator(".desk-story article").filter({ hasText: "P2 delivery" });
  const summary = reply.locator(".chat-stat");
  await expect(summary).toHaveCount(1);
  await expect(summary).toContainText("orders.py+501-0");
  await summary.click();
  await expect(reply.locator(".chat-code").first()).toBeVisible();
  expect(await reply.locator(".chat-code").count()).toBeLessThan(401);
  await expect(reply).not.toContainText("assert final_key");
  await draft.fill("审查后保留");
  expect(chunks).toEqual([]);
  await reply.getByRole("button", { name: /已截断.*Git 审查/ }).click();
  await expect(page.locator(".desk-linked-git")).toContainText("assert final_key");
  expect(chunks).toHaveLength(1);
  await button("返回对话").click();
  await expect(draft).toHaveText("审查后保留");
  await reply.locator(".chat-code").first().click();
  await page.getByRole("textbox", { name: "行批注", exact: true }).fill("check key");
  await button("暂存批注").click();
  await button("发送当前文件批注").click();
  await expect(page.locator(".desk-story")).toContainText("P2 note received");
  await expect(draft).toHaveText("审查后保留");
});
