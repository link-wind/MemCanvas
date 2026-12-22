import { expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "./engine";

test.setTimeout(90000);

async function checkLayout(page: Page) {
  for (const [width, height] of [
    [1024, 680],
    [1440, 900],
  ]) {
    await page.setViewportSize({ width, height });
    for (const colorScheme of ["dark", "light"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await expect
        .poll(() => page.evaluate(() => matchMedia("(prefers-color-scheme: dark)").matches))
        .toBe(colorScheme === "dark");
      expect(
        await page.evaluate(() =>
          Math.max(
            document.documentElement.scrollWidth - innerWidth,
            ...Array.from(
              document.querySelectorAll(".desk-log, .chat-patch, .chat-peek, .desk-compose"),
              (el) => el.scrollWidth - el.clientWidth,
            ),
          ),
        ),
      ).toBe(0);
    }
  }
}

function query(root: string, sql: string) {
  return JSON.parse(
    execFileSync("sqlite3", ["-readonly", "-json", join(root, "project", "memcanvas.db"), sql], {
      encoding: "utf8",
    }) || "[]",
  );
}

test("P4 parallel order workers, quiet relay, review, native follow-up and recall", async ({
  page,
  request,
  engine: { url, root },
}) => {
  const repo = join(root, "orders");
  execFileSync("git", ["init", "-q", "-b", "main", repo]);
  execFileSync("git", [
    "-C",
    repo,
    "-c",
    "user.name=Test",
    "-c",
    "user.email=test@example.test",
    "commit",
    "--allow-empty",
    "-qm",
    "baseline",
  ]);
  await expect(await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).toBeOK();
  const heavy: string[] = [];
  page.on("request", (req) => {
    if (/TaskPlanWorkbench-|RepoPage-|vendor-flow-|vendor-elk-/.test(req.url())) heavy.push(req.url());
  });
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  await page.goto(url);
  const draft = page.getByRole("textbox", { name: "任务描述", exact: true });
  await draft.fill("订单模块同 key 不同金额抛 ValueError。抛异常时保持原订单不变。\n/plan");
  await draft.press("Enter");
  const created = page.waitForResponse(url + "/api/canvases/empty_m2/tasks");
  await button("创建目标草案").click();
  const goal = await (await created).json();
  const task = url + "/api/tasks/" + goal.task.id;
  const snapshot = async () => (await request.get(task + "/snapshot")).json();
  // CLI drafting only proposes read-only items. Supply the coordinator's writable
  // proposal through the real revision API, without granting execution authority.
  const proposal = await request.post(task + "/drafts", {
    data: {
      expected_revision: goal.draft.revision,
      max_concurrency: 2,
      items: [
        ["implement", "实现员", "orders.py"],
        ["test", "测试员", "test_orders.py"],
      ].map(([key, title, path]) => ({
        item_key: key,
        title,
        prompt: title + "负责 " + path,
        executor: "codex",
        model: "p4-" + key,
        permission_mode: "ask",
        execution_location: "worktree",
        transport: "app-server",
        allowed_scope: [path],
      })),
    },
  });
  await expect(proposal).toBeOK();
  await expect(page.locator(".chat-plan")).toContainText("test_orders.py");
  await expect(page.locator(".chat-plan")).toContainText("实现员");
  expect((await snapshot()).attempts).toEqual([]);
  expect(query(root, "SELECT id FROM execution_checkouts")).toEqual([]);
  await button("确认并开始").click();
  await expect(page.locator(".chat-dock")).toContainText("2 个工作者");
  const paths = await Promise.all(
    ["implement", "test"].map(async (key) => {
      const marker = join(root, "p4-" + key);
      await expect.poll(() => readFile(marker, "utf8").catch(() => "")).toBeTruthy();
      return readFile(marker, "utf8");
    }),
  );
  expect(new Set([...paths, repo]).size).toBe(3);
  await page.locator(".chat-dock button").first().click();
  await expect(page.locator(".chat-peek")).toBeVisible();
  await checkLayout(page);
  await button("关闭速览").click();
  await page.evaluate(() => {
    const observer = new MutationObserver((records) => {
      for (const record of records)
        for (const node of record.addedNodes) {
          const attention = ".chat-attention, .desk-request, [data-decision]";
          if (node instanceof Element && (node.matches(attention) || node.querySelector(attention)))
            document.body.dataset.interruption = "true";
        }
    });
    observer.observe(document.body, { childList: true, subtree: true });
  });
  expect((await snapshot()).pending_decision_count).toBe(0);
  await writeFile(join(root, "release-workers"), "");
  const qa = page.getByRole("button", { name: /协作问答/ });
  await expect(qa).toHaveCount(1);
  await qa.click();
  expect((await snapshot()).pending_decision_count).toBe(0);
  await expect(page.locator(".chat-detail")).toContainText("抛异常时保持原订单不变");
  await expect
    .poll(async () => (await snapshot()).attempts.map((a: { status: string }) => a.status))
    .toEqual(["awaiting_verification", "awaiting_verification"]);
  const delivered = await snapshot();
  expect(delivered.pending_decision_count).toBe(0);
  expect(query(root, "SELECT id FROM coordination_decisions")).toEqual([]);
  await expect(page.locator("body")).not.toHaveAttribute("data-interruption", "true");
  expect(query(root, "SELECT message_type FROM coordination_events WHERE message_type='agent_qa'")).toEqual([
    { message_type: "agent_qa" },
  ]);
  const combined = join(root, "combined");
  await mkdir(combined);
  for (const [i, file] of ["orders.py", "test_orders.py"].entries())
    await copyFile(join(paths[i], file), join(combined, file));
  execFileSync("python3", ["-B", "test_orders.py"], { cwd: combined });
  for (const attempt of delivered.attempts) {
    await expect(
      await request.post(task + "/items/" + attempt.item_id + "/verify", { data: { expected_attempt: 1 } }),
    ).toBeOK();
  }
  const receipts = () =>
    query(
      root,
      "SELECT id, session_id, handoff_json, verification_status FROM plan_item_attempts ORDER BY id",
    );
  const before = receipts();
  expect(before.map((a: { verification_status: string }) => a.verification_status)).toEqual([
    "verified",
    "verified",
  ]);
  const tester = before.find((a: { handoff_json: string }) =>
    JSON.parse(a.handoff_json).changed_files.includes("test_orders.py"),
  );
  const worker = page.locator('[data-worker="' + tester.id + '"]');
  const row = worker.locator(".chat-stat");
  await expect(row).toHaveCount(1);
  await expect(row).toHaveAttribute("aria-expanded", "false");
  await expect(row).toContainText("test_orders.py+10-0");
  await row.click();
  const assertion = "assert orders == original";
  await worker.locator(".chat-code").filter({ hasText: assertion }).click();
  await page.getByRole("textbox", { name: "行批注", exact: true }).fill("复核原订单");
  await button("暂存批注").click();
  await checkLayout(page);
  await page.getByRole("button", { name: /带入输入框/ }).click();
  await expect(button("test_orders.py:10 ×")).toBeVisible();
  const sending = page.waitForRequest((r) => (r.postData() ?? "").includes("lineTextFingerprint"));
  await button("发送全部批注").click();
  expect(JSON.parse((await sending).postDataJSON().prompt.split("\n").at(-1))).toMatchObject([
    {
      path: "test_orders.py",
      line: 10,
      side: "add",
      comment: "复核原订单",
      targetAttemptId: tester.id,
      targetSessionId: tester.session_id,
      lineTextFingerprint: "sha256:" + createHash("sha256").update(assertion).digest("hex"),
    },
  ]);
  await expect(page.locator(".desk-story")).toContainText("已收到订单行批注");
  await expect(button("test_orders.py:10 ×")).toHaveCount(0);
  expect(query(root, "SELECT status FROM checkout_leases WHERE role='writer'")).toEqual([
    { status: "released" },
    { status: "released" },
  ]);
  await worker.getByText("继续追问").click();
  await page.getByLabel("只读追问", { exact: true }).fill("哪一行断言原订单未变？");
  await button("发送追问").click();
  await expect(page.locator("[data-follow-up]")).toContainText("test_orders.py:10 · " + assertion);
  const follow = (await snapshot()).follow_ups[0].payload;
  expect(follow).toMatchObject({
    resume_mode: "native",
    session_id: tester.session_id,
    read_only: true,
    follow_up_of_attempt_id: tester.id,
  });
  const { run } = await (await request.get(url + "/api/agent/runs/" + follow.follow_up_run_id)).json();
  expect(run).toMatchObject({
    session_id: tester.session_id,
    follow_up_of_attempt_id: tester.id,
    config: { permission_mode: "read-only" },
  });
  expect(receipts()).toEqual(before);
  const rule = "订单模块同 key 不同金额抛 ValueError，保持原订单不变。";
  const candidate = page.locator(".chat-memory").filter({ hasText: "建议记住：" + rule });
  await expect(candidate.getByText("忽略")).toBeVisible();
  await candidate.getByText("采纳").click();
  await expect(page.getByText(/已记住 · v1/)).toBeVisible();
  const versions = () => query(root, "SELECT * FROM snapshot_nodes WHERE version=1");
  const accepted = versions();
  expect(accepted).toMatchObject([{ content: rule, kind: "decision" }]);
  await button("所有会话").click();
  await page
    .getByRole("navigation", { name: "项目会话" })
    .getByRole("button", { name: "新建独立会话" })
    .click();
  await page.getByRole("dialog").getByRole("textbox").first().fill("复查订单");
  await button("保存").click();
  await expect(page.locator(".desk-tabs")).toContainText("复查订单");
  await page.getByRole("button", { name: /^选择模型，/ }).click();
  await page.getByLabel("搜索模型").fill("basic");
  await button("使用自定义模型 “basic”").click();
  await draft.fill("请检查订单模块");
  await page.locator(".chat-send:visible").click();
  await page
    .locator("[data-thread]:visible")
    .getByRole("button", { name: "引用详情" })
    .click();
  await expect(page.locator("[data-thread]:visible .chat-memory .chat-detail")).toContainText(rule);
  await expect(page.locator("[data-thread]:visible article")).toHaveAttribute("data-run-status", "completed");
  const fresh = query(
    root,
    "SELECT session_id,memory_hits_json FROM agent_runs WHERE prompt='请检查订单模块'",
  );
  expect(fresh).toHaveLength(1);
  expect(JSON.parse(fresh[0].memory_hits_json)).toMatchObject([{ node_id: accepted[0].id, version: 1 }]);
  await checkLayout(page);
  expect(versions()).toEqual(accepted);
  expect(heavy).toEqual([]);
});

test.describe("P4 pre-v0.5 workspace copy", () => {
  test.use({ legacy: true });

  test("historical plan, chat and accepted memory survive settings and canvas", async ({
    page,
    engine: { url, root },
  }) => {
    const button = (name: string) => page.getByRole("button", { name, exact: true });
    await page.goto(url);
    await page.locator(".desk-work summary").click();
    const history = page.locator(".desk-work");
    await expect(history).toContainText("历史验收计划");
    await expect(history.getByText("原计划")).toBeVisible();
    await expect(history).toContainText("只读归档");
    await expect(history.getByRole("button", { name: /历史验收计划/ })).toHaveCount(0);
    await history.getByRole("button", { name: /历史订单会话/ }).click();
    const thread = page.locator('[data-thread="old_chat"]');
    await expect(thread).toContainText("旧版交付摘要");
    const draft = page.getByRole("textbox", { name: "任务描述", exact: true });
    await draft.fill("待确认的订单草稿");
    await draft.press("ControlOrMeta+,");
    const settings = page.getByRole("main", { name: "设置" });
    const search = settings.getByRole("searchbox", { name: "搜索设置" });
    await search.fill("Codex");
    await search.press("Enter");
    await expect(settings.getByLabel("Codex", { exact: true })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(settings).toBeHidden();
    await expect(draft).toHaveText("待确认的订单草稿");
    await expect(thread).toContainText("旧版交付摘要");
    await button("项目记忆").click();
    await button("空间图谱").click();
    await expect(page.locator(".desk-linked-canvas .react-flow__node")).toContainText("历史订单约定");
    await checkLayout(page);
    await button("返回对话").click();
    await expect(thread).toContainText("旧版交付摘要");
    await expect(draft).toHaveText("待确认的订单草稿");
    execFileSync("../../.venv/bin/python", [
      "-c",
      [
        "import sys; from pathlib import Path",
        "sys.path.insert(0, '../../tests')",
        "from p4_workspace import assert_preserved",
        "root = Path(sys.argv[1])",
        "assert_preserved(root / 'project', root / 'v04.db')",
      ].join("\n"),
      root,
    ]);
  });
});
