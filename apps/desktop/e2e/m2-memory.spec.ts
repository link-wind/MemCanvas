import { expect, type APIRequestContext } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { simulateLegacyEmptyWorkspace, test } from "./engine";

test.setTimeout(90000);

async function memoryRepo(request: APIRequestContext, url: string, root: string) {
  const repo = join(root, "memory-git");
  execFileSync("git", ["init", "-q", "-b", "main", repo]);
  await writeFile(join(repo, "boot.py"), "original\n");
  execFileSync("git", ["-C", repo, "add", "."]);
  execFileSync("git", ["-C", repo, "-c", "user.name=Tester", "-c", "user.email=test@example.test",
    "commit", "-qm", "init"]);
  await expect(await request.post(url + "/api/workspace/bind-repo", { data: { repo_root: repo } })).toBeOK();
  return repo;
}

async function verifiedTask(request: APIRequestContext, url: string, nodeId: string) {
  const api = url + "/api/canvases/empty_m2";
  const task = await (await request.post(api + "/tasks", { data: {
    goal: "复核订单冲突", references: [{ kind: "node", ref: nodeId }],
    items: [{ item_key: "audit", executor: "codex", model: "p3", prompt: "复核订单冲突",
      transport: "app-server", permission_mode: "read-only" }],
  } })).json();
  const path = url + "/api/tasks/" + task.task.id;
  await expect(await request.post(path + "/confirm", { data: { draft_revision: task.draft.revision,
    confirmation_key: "confirm-p3", plan_digest: task.plan_digest } })).toBeOK();
  const item = async () => (await (await request.get(path + "/snapshot")).json()).items[0];
  await expect.poll(async () => (await item()).status).toBe("awaiting_verification");
  await expect(await request.post(path + "/items/" + (await item()).id + "/verify",
    { data: { expected_attempt: 1 } })).toBeOK();
  return path;
}

test("linked canvas preserves the conversation and reuses a reviewed decision in the next task", async ({
  page, request, engine: { url, root },
}) => {
  await memoryRepo(request, url, root);
  const api = url + "/api/canvases/empty_m2";
  const seed = await request.post(api + "/nodes", { data: {
    kind: "decision", title: "启动约定", content: "首屏不等待 Git", expected_rev: 0,
  } });
  expect(seed.ok()).toBeTruthy();
  const original = (await seed.json()).node;
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const capture = async (name: string) => {
    if (process.env.MC_CAPTURES) await page.screenshot({ path: join(process.env.MC_CAPTURES, name + ".png") });
  };
  await page.setViewportSize({ width: 1024, height: 680 });
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await page.goto(url);
  const prompt = page.getByLabel("任务描述", { exact: true });
  await prompt.fill("检查启动路径");
  await prompt.evaluate(e => window.getSelection()!.setBaseAndExtent(e.firstChild!.firstChild!, 1, e.firstChild!.firstChild!, 3));
  await button("项目记忆").click();
  await button("空间图谱").click();
  await expect(page.locator(".desk-linked-canvas .react-flow__node")).toBeVisible();
  await expect(page.locator(".desk-resources")).toHaveCount(0);
  await button("返回对话").click();
  await expect(prompt).toBeFocused();
  expect(await prompt.evaluate(() => [window.getSelection()!.anchorOffset, window.getSelection()!.focusOffset])).toEqual([1, 3]);
  await button("项目画布").click();
  await page.locator(".react-flow__node").click();
  const viewport = page.locator(".react-flow__viewport");
  const transform = await viewport.evaluate(el => (el as HTMLElement).style.transform);
  await capture("linked-map");
  await button("引用到对话").click();
  await expect(page.locator('.mc-prompt [data-pill="memoryRef"]')).toContainText("启动约定");
  await button("带引用起草分工").click();
  await button("调整细节").click();
  const goal = page.getByLabel("目标描述");
  await expect(goal).toHaveValue("检查启动路径");
  await expect(page.locator(".coord-refs")).toContainText("启动约定");
  await button("移除引用 启动约定").click();
  await expect(page.locator(".coord-refs")).not.toContainText("启动约定");
  await goal.fill("只读验证启动约定");
  await goal.press("Escape");
  await expect(goal).toHaveValue("只读验证启动约定");
  await button("从画布引用").click();
  await expect.poll(() => viewport.evaluate(el => (el as HTMLElement).style.transform)).toBe(transform);
  await button("项目解构与记忆").click();
  await page.getByLabel("启动约定", { exact: true }).check();
  await capture("linked-list");
  await button("引用到草案").click();
  await expect(goal).toHaveValue("只读验证启动约定");
  await expect(page.locator(".coord-refs")).toContainText("启动约定");
  await expect(page.locator(".react-flow__node:visible")).toHaveCount(0);
  await button("项目画布").click();
  await button("完整编辑器").click();
  await expect(page.locator(".react-flow__node:visible")).toHaveCount(1);
  await page.getByRole("navigation", { name: "工作台" }).getByRole("button", { name: "Bot 主页" }).click();
  await expect(page.locator(".react-flow__node:visible")).toHaveCount(0);
  await expect(goal).toHaveValue("只读验证启动约定");
  await expect(page.locator(".coord-refs")).toContainText("启动约定");
  await button("关闭任务标签").click();
  await button("切换资源栏").click(); await button("新建目标分工").click();
  await button("调整细节").click();
  await expect(goal).toHaveValue("只读验证启动约定");
  await expect(page.locator(".coord-refs")).toContainText("启动约定");
  await capture("linked-draft");
  await button("创建目标草案").click();
  await page.getByLabel("起草模型", { exact: true }).fill("fixture/plan");
  await button("核对授权与模型范围").click();
  await button("只读起草分工").click();
  await expect(page.getByLabel("预期交付")).toHaveValue("Bundle measurements");
  expect(await (await request.get(api + "/agent/runs")).json()).toEqual([]);
  await button("确认并启动 1 项").click();
  const item = page.locator('[data-plan-item="a"]');
  await expect(item).toContainText("待验收");
  await item.getByRole("button", { name: "打开会话" }).click();
  await expect(item).toBeHidden();
  await button("返回").click();
  await expect(item).toBeVisible();
  await item.getByRole("button", { name: "证据与输入" }).click();
  await expect(page.getByTestId("delivered-inputs-panel")).toContainText("启动约定");
  await button("对比当前状态").click();
  await expect(page.getByTestId("runtime-memory-compare")).toContainText("首屏不等待 Git");
  await item.getByRole("button", { name: "验收通过" }).click();
  await button("生成记忆候选").click();
  const candidate = page.locator("[data-candidate]");
  await expect(candidate).toContainText("新增决策");
  await expect(candidate).toContainText("启动约定");
  await button("编辑后采纳").click();
  await page.getByLabel("记忆标题").fill("启动验收证据");
  await page.getByLabel("记忆内容").fill("经验证，首屏先于 Git 刷新完成。");
  await button("执行与验收").click();
  await button("任务记忆").click();
  await expect(page.getByLabel("记忆标题")).toHaveValue("启动验收证据");
  await capture("linked-review");
  await button("采纳").click();
  await expect(candidate).toContainText("已采纳");
  const after = await (await request.get(api)).json();
  expect(after.nodes).toHaveLength(2);
  expect(after.nodes.find((n: { id: string }) => n.id === original.id).content).toEqual(original.content);
  const evidence = after.nodes.find((n: { id: string }) => n.id !== original.id);
  expect(evidence.kind).toBe("decision");
  expect(after.edges.some((e: { src_ref: string; dst_ref: string }) =>
    e.src_ref.endsWith(":" + evidence.id) && e.dst_ref.endsWith(":" + original.id))).toBeTruthy();
  await page.setViewportSize({ width: 1440, height: 900 });
  await button("在画布定位 · 启动验收证据").click();
  await expect(page.locator(".react-flow__node.selected")).toContainText("启动验收证据");
  await expect(button("发起草案")).toBeVisible();
  if (process.env.MC_CAPTURES) {
    await expect(page.getByText("已生成 1 条候选，请逐条审阅", { exact: true })).toBeHidden();
    await capture("linked-evidence");
  }
  await page.locator(".react-flow__node").filter({ hasText: "启动约定" }).click({ modifiers: ["Shift"] });
  await expect(page.locator(".desk-memory-actions")).toContainText("已选 2 条");
  await button("清空").click();
  await expect(page.locator(".react-flow__node.selected")).toHaveCount(0);
  await expect(button("发起草案")).toBeDisabled();
  await button("项目解构与记忆").click();
  const index = page.getByRole("complementary", { name: "项目记忆与模块索引" });
  await expect(index.getByText("任务 1", { exact: true })).toHaveCount(2);
  await capture("linked-adopted");
  await index.getByRole("button", { name: "#1", exact: true }).first().click();
  await expect(page.locator(".coord-head")).toContainText("只读验证启动约定");
  await button("新建目标分工").click();
  await button("调整细节").click();
  await expect(goal).toHaveValue("");
  await button("从画布引用").click();
  await button("项目解构与记忆").click();
  await index.getByLabel("启动约定", { exact: true }).uncheck();
  await index.getByLabel("启动验收证据", { exact: true }).check();
  await button("引用到草案").click();
  await goal.fill("复用上次验收结果");
  await button("创建目标草案").click();
  await expect(page.locator(".coord-head")).toContainText("#2");
  await expect(page.locator(".coord-refs")).toContainText("经验证，首屏先于 Git 刷新完成。");
});

test("writing a decision keeps edits through a concurrent change and requires a fresh review", async ({
  page, request, engine: { url, root },
}) => {
  await memoryRepo(request, url, root);
  const api = url + "/api/canvases/empty_m2";
  const postNode = (data: Record<string, unknown>) => request.post(api + "/nodes", {
    data: { title: "启动约定", kind: "decision", ...data },
  });
  const seed = await (await postNode({ expected_rev: 0, content: "旧的项目约定" })).json();
  await verifiedTask(request, url, seed.node.id);
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await page.goto(url);
  await button("项目记忆").click();
  await button("空间图谱").click();
  await button("项目解构与记忆").click();
  await button("候选 (1)").click();
  await page.getByLabel("写回方式").selectOption(seed.node.id);
  const content = page.getByLabel("记忆内容");
  await content.fill("用户拟写入的内容");
  const changed = await postNode({ expected_rev: seed.working_rev, node_id: seed.node.id, content: "另一位编辑者的修改" });
  expect(changed.ok()).toBeTruthy();
  const accept = button("确认更新原决策");
  await accept.click();
  await expect(accept).toBeDisabled();
  await expect(content).toHaveValue("用户拟写入的内容");
  await expect(page.locator(".coord-review-version")).toContainText("旧的项目约定");
  await expect(page.locator(".coord-review-version")).toContainText("另一位编辑者的修改");
  const readCanvas = async () => (await request.get(api)).json();
  expect((await readCanvas()).nodes[0].content).toBe("另一位编辑者的修改");
  if (process.env.MC_CAPTURES) await page.screenshot({ path: join(process.env.MC_CAPTURES, "linked-conflict.png") });
  await button("已重新核对").click();
  const intervening = await postNode({
    expected_rev: (await changed.json()).working_rev, node_id: seed.node.id, content: "核对后又更新的约定",
  });
  expect(intervening.ok()).toBeTruthy();
  await accept.click();
  await expect(accept).toBeDisabled();
  await expect(content).toHaveValue("用户拟写入的内容");
  await expect(page.locator(".coord-review-version")).toContainText("核对后又更新的约定");
  expect((await readCanvas()).nodes[0].content).toBe("核对后又更新的约定");
  await button("已重新核对").click();
  await accept.click();
  await expect(page.locator("[data-candidate]")).toContainText("已采纳");
  const after = await readCanvas();
  expect(after.nodes).toHaveLength(1);
  expect(after.nodes[0]).toMatchObject({ id: seed.node.id, kind: "decision", content: "用户拟写入的内容" });
});

test("workbench keeps legacy pages, session navigation, search and settings in context", async ({
  page, request, engine: { url },
}) => {
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const capture = async (name: string) => {
    if (process.env.MC_CAPTURES) await page.screenshot({
      path: join(process.env.MC_CAPTURES, name + ".png"), animations: "disabled",
    });
  };
  const api = url + "/api/canvases/empty_m2";
  const project = await (await request.get(url + "/api/workspace")).json();
  const seed = await request.post(api + "/nodes", { data: {
    kind: "decision", title: "启动耗时约定", content: "首屏不等待 Git", expected_rev: 0,
  } });
  expect(seed.ok()).toBeTruthy();
  await page.setViewportSize({ width: 1024, height: 680 });
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  let allowCatalog!: () => void;
  const deferred = new Promise<void>(resolve => { allowCatalog = resolve; });
  const lintRequest = page.waitForRequest(api + "/lint");
  await page.route(api + "/lint", async route => {
    await deferred;
    await route.continue();
  }, { times: 1 });
  await page.route("**/api/coding-agents", async route => {
    await deferred;
    await route.continue();
  });
  await page.goto(url);
  const draft = page.getByRole("textbox", {name: "任务描述", exact: true});
  try {
    await lintRequest;
    await expect(page.getByText("正在检测本机 Agent，可先输入目标")).toBeVisible();
    await draft.fill("验证首屏与会话切换");
    await button("项目记忆").click();
    await button("空间图谱").click();
    await expect(page.locator(".desk-linked-canvas")).toContainText("正在打开画布");
    await button("返回对话").click();
  } finally {
    allowCatalog();
  }
  await expect(page.getByText("正在检测本机 Agent，可先输入目标")).toBeHidden();
  await expect(draft).toHaveText("验证首屏与会话切换");
  await draft.press("Control+,");
  const dialog = page.getByRole("dialog");
  await expect(page.getByRole("main", { name: "设置" })).toBeVisible();
  await capture("settings-dark");
  await page.keyboard.press("Control+Shift+k");
  await expect(dialog).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(draft).toBeFocused();
  await draft.press("Control+Shift+k");
  await dialog.getByRole("combobox").fill("启动耗时约定");
  await dialog.getByRole("option", {name:/启动耗时约定/}).click();
  await expect(page.locator(".desk-linked-canvas .react-flow__node.selected")).toContainText("启动耗时约定");
  await button("返回对话").click();
  await expect(draft).toHaveText("验证首屏与会话切换");
  await expect(draft).toBeFocused();
  await button("所有会话").click();
  const directory = page.getByRole("navigation", {name:"项目会话"});
  await expect(directory).toBeVisible();
  await directory.getByRole("button", {name:"新建独立会话"}).click();
  await dialog.getByRole("textbox").first().fill("检查首屏等待");
  await button("保存").click();
  await expect(page.locator(".desk-tabs")).toContainText("检查首屏等待");
  await draft.fill("保留这个会话的草稿");
  await button("关闭标签").click();
  await expect(draft).toHaveText("验证首屏与会话切换");
  await directory.getByText("检查首屏等待").click();
  await expect(draft).toHaveText("保留这个会话的草稿");
  await expect(page.locator(".desk-resources")).toHaveCount(0);
  await capture("directory");
  await draft.press("Control+k");
  const search = page.getByRole("searchbox");
  await expect(search).toBeFocused();
  await search.fill("不存在的会话名");
  await expect(directory).toContainText("没有匹配的会话");
  await search.press("Escape");
  await expect(search).toHaveValue("");
  await page.emulateMedia({colorScheme:"light",reducedMotion:"reduce"});
  await button("设置").click();
  await capture("settings-light");
  await page.keyboard.press("Escape");
  await expect(button("设置")).toBeFocused();
  await button("管理会话").click();
  await expect(page.getByRole("navigation", {name:"工作台"})).toBeVisible();
  await page.reload();
  await expect(directory).toBeVisible();
  await expect(directory).toContainText("检查首屏等待");
  await expect(draft).toHaveText("验证首屏与会话切换");
  for (const route of ["files", "canvas"]) {
    await page.evaluate(({dir,route}) => localStorage.setItem("mc:page:" + dir,route),
      {dir:project.workspace_dir,route});
    if (route === "canvas")
      await page.route(api, route => route.fulfill({ status: 503, json: { detail: "临时不可用" } }), { times: 1 });
    await page.reload();
    await expect(page.locator(route === "files" ? ".desk-linked-git" : ".desk-linked-canvas")).toBeVisible();
    if (route === "canvas") {
      const linked = page.locator(".desk-linked-canvas");
      await expect(linked).toContainText("无法打开画布");
      await linked.getByRole("button", {name: "重试"}).click();
      await expect(linked.locator(".react-flow")).toBeVisible();
    }
    await expect(page.locator(".desk-resources")).toHaveCount(0);
    await button("返回对话").click();
    await expect(draft).toBeVisible();
  }
  expect(await (await request.get(api + "/agent/runs")).json()).toHaveLength(0);
  await draft.fill("切换项目之前保留的内容");
  await button("添加项目").click();
  await dialog.getByText("新建空白项目", {exact:true}).click();
  await dialog.getByLabel("项目名称").fill("another-project");
  await button("创建").click();
  await button("留在当前项目").click();
  await expect(dialog).toContainText("已留在当前项目");
  await page.keyboard.press("Escape");
  await expect(draft).toHaveText("切换项目之前保留的内容");
  await button("添加项目").click();
  await dialog.getByText("新建空白项目", {exact:true}).click();
  await dialog.getByLabel("项目名称").fill("another-project");
  await button("创建").click();
  await button("丢弃草稿并切换").click();
  // switch_workspace creates the initial canvas for a new project.
  await expect(button("切换项目")).toContainText("another-project");
  await expect(draft).toHaveText("");
  await button("所有会话").click();
  await expect(directory).toBeVisible();
  await expect(directory).not.toContainText("检查首屏等待");
  expect((await (await request.get(url + "/api/workspace")).json()).workspace_dir).toMatch(/another-project$/);

  await simulateLegacyEmptyWorkspace(page);
  await page.reload();
  await expect(button("打开项目")).toBeVisible();
  await capture("empty-project");
  await button("新建空白画布").click();
  await page.locator("#new-canvas-title").fill("另一个项目");
  await dialog.getByRole("button", {name: "确认", exact: true}).click();
  await expect(draft).toHaveText("");
});

test("edit from the Bot canvas directory, browse another map and return to the original draft", async ({
  page, request, engine: { url },
}) => {
  const first = url + "/api/canvases/empty_m2";
  const seed = await request.post(first + "/nodes", { data: {
    kind: "decision", title: "连接策略", content: "先连接，再加载画布", expected_rev: 0,
  } });
  expect(seed.ok()).toBeTruthy();
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  await page.setViewportSize({width: 1024, height: 680});
  await page.emulateMedia({colorScheme:"dark", reducedMotion:"reduce"});
  await page.goto(url);
  const draft = page.getByLabel("任务描述", {exact:true});
  await draft.fill("原始草稿");
  await button("项目记忆").click();
  await button("空间图谱").click();
  await button("画布目录").click();
  const directory = page.locator(".desk-map-directory");
  await directory.getByRole("searchbox").fill("连接");
  await directory.getByRole("button", {name:/决策.*连接策略/}).click();
  await button("节点详情").click();
  const details = page.locator(".desk-map-details");
  const title = details.locator("#node-insp-title");
  await expect(title).toHaveValue("连接策略");
  await title.fill("按需载入画布");
  await title.blur();
  await expect(page.locator(".react-flow__node")).toContainText("按需载入画布");
  await directory.getByRole("searchbox").fill("");
  await expect(page.locator(".react-flow")).toHaveCount(1);
  await expect(page.locator("[data-workbench=bots]")).toBeVisible();
  await page.getByRole("button", { name: /^画布诊断/ }).click();
  const diagnostics = page.getByRole("dialog", { name: "画布结构与语义诊断" });
  await expect(diagnostics).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(diagnostics).toBeHidden();
  await expect(title).toBeVisible();
  for (const width of [1024, 1440]) {
    await page.setViewportSize({width, height: width === 1024 ? 680 : 900});
    await page.emulateMedia({ colorScheme: width === 1024 ? "dark" : "light" });
    for (const element of [directory, details, page.locator(".desk-context"), page.locator(".desk-memory-actions")]) {
      expect(await element.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    }
    if (process.env.MC_CAPTURES) await page.screenshot({path: join(process.env.MC_CAPTURES,"canvas-" + width + ".png"), animations:"disabled"});
  }
  await button("收起详情").click();
  await page.locator(".react-flow__node").dblclick();
  await expect(title).toHaveValue("按需载入画布");
  await button("返回对话").click();
  await expect(draft).toBeFocused();
  await expect(draft).toHaveText("原始草稿");
  await expect(page.locator(".desk-resources")).toHaveCount(0);
  await button("项目画布").click();
  await expect(button("画布目录")).toHaveAttribute("aria-expanded", "false");
  await button("画布目录").click();
  await directory.getByRole("button", { name: "新建画布" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox").first().fill("另一张画布");
  await dialog.getByRole("textbox").first().press("Enter");
  await expect(page.locator(".desk-map-title")).toHaveText("另一张画布");
  await expect(button("引用到对话")).toHaveCount(0);
  await button("返回对话").click();
  await expect(draft).toHaveText("原始草稿");
  await expect(draft).toBeFocused();
  await button("项目画布").click();
  await expect(page.locator(".react-flow__node")).toContainText("按需载入画布");
});

test("search settings, keep drafts, persist canvas behavior and return from the inspector", async ({
  page, request, engine: { url },
}) => {
  const seed = await request.post(url + "/api/canvases/empty_m2/nodes", {data: {
    title: "推迟模型加载", kind: "decision", content: "先允许输入", expected_rev: 0,
  }});
  await expect(seed).toBeOK();
  await page.setViewportSize({ width: 1024, height: 680 });
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await page.goto(url);
  const button = (name: string) => page.getByRole("button", {name, exact:true});
  const dialog = page.getByRole("main", { name: "设置", exact: true });
  const tab = (name: string) => dialog.getByRole("tab", {name, exact: true});
  const search = dialog.getByRole("searchbox", {name:"搜索设置"});
  const capture = async (name: string) => {
    if (process.env.MC_CAPTURES) await page.screenshot({path: join(process.env.MC_CAPTURES, name+".png"), animations:"disabled"});
  };
  const draft = page.getByLabel("任务描述", {exact: true});
  await draft.fill("原对话仍在这里");
  await draft.press("Control+,");
  await expect(search).toBeFocused();
  await search.fill("does not match");
  await expect(dialog.getByText("没有匹配的设置")).toBeVisible();
  await search.press("Escape");
  await expect(search).toHaveValue("");
  await search.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(draft).toBeFocused();
  await draft.press("Control+,");
  await expect(search).toBeFocused();
  await search.fill("codex");
  await search.press("Enter");
  await expect(dialog.getByLabel("Codex", {exact:true})).toBeFocused();
  await dialog.locator("details[data-setting=cli-codex] summary").click();
  await expect(dialog.getByLabel("Codex", {exact:true})).toBeHidden();
  await expect(dialog.getByRole("button",{name:"保存 Agent 设置"})).toBeInViewport();
  await capture("local-agents");
  await page.keyboard.press("Control+f");
  await expect(search).toBeFocused();
  await search.fill("magpie");
  await expect(dialog.getByText("没有匹配的设置")).toBeVisible();
  await search.fill("cli");
  await search.press("ArrowDown");
  await expect(dialog.getByRole("option", {selected:true})).toBeVisible();
  await search.press("Escape");
  await expect(dialog.getByRole("tab")).toHaveCount(6);
  await expect(dialog.getByRole("tab", {name:"模型服务"})).toHaveCount(0);
  await tab("AI 提供商账户").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(dialog.getByText("developer@example.test", {exact:true})).toBeVisible();
  await expect(dialog.getByText("已用 31%")).toBeVisible();
  await expect(dialog.getByText("已用 0%")).toBeVisible();
  const filter = dialog.getByRole("searchbox", { name: "搜索提供商和账户" });
  await capture("accounts-dark");
  await filter.fill("developer@");
  await expect(dialog.locator(".account-heading")).toHaveCount(1);
  await filter.press("Escape");
  await expect(dialog.getByRole("button", {name:/Claude Code/})).toBeVisible();
  await dialog.getByRole("button", {name:"刷新账户"}).click();
  await expect(dialog.getByRole("button", {name:"刷新账户"})).toBeEnabled();
  await dialog.getByRole("button", {name:"配置路径"}).click();
  await expect(dialog.getByLabel("Codex", {exact:true})).toBeFocused();
  await search.fill("memory.md");
  await search.press("Enter");
  await expect(dialog.getByLabel("MEMORY.md")).toBeFocused();
  await dialog.getByLabel("MEMORY.md").fill("只在当前窗口中保留");
  await tab("导出与备份").click();
  await dialog.getByLabel("覆盖当前工作区").check();
  await tab("快捷键").click();
  await expect(dialog.getByText("打开设置", {exact:true})).toBeVisible();
  await tab("快捷键").press("Home");
  await expect(tab("常规")).toBeFocused();
  await tab("导出与备份").click();
  await expect(dialog.getByLabel("覆盖当前工作区")).not.toBeChecked();
  await tab("项目记忆").click();
  await expect(dialog.getByLabel("MEMORY.md")).toHaveValue("只在当前窗口中保留");
  await search.fill("画布");
  await capture("preferences-search");
  await search.press("Escape");
  await tab("常规").click();
  await dialog.getByRole("switch", {name:"单击显示节点详情"}).click();
  await dialog.getByRole("switch", {name:"画布小地图"}).click();
  await dialog.getByRole("button", {name:"浅色", exact:true}).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme","light");
  await page.setViewportSize({width:1440, height:900});
  await capture("preferences-wide");
  await tab("AI 提供商账户").click();
  await expect(dialog.getByText("已用 31%")).toBeVisible();
  await capture("accounts-light");
  await button("关闭设置").click();
  await expect(draft).toBeFocused();
  await expect(draft).toHaveText("原对话仍在这里");
  await page.reload();
  await button("项目记忆").click();
  await button("空间图谱").click();
  await page.locator(".react-flow__node").click();
  await expect(page.locator(".desk-map-details #node-insp-title")).toHaveValue("推迟模型加载");
  await expect(page.locator(".react-flow__minimap")).toBeVisible();
  await page.keyboard.press("Control+,");
  await expect(dialog.getByRole("switch", {name:"单击显示节点详情"})).toBeChecked();
  await tab("项目记忆").click();
  await expect(dialog.getByLabel("MEMORY.md")).toBeEnabled();
  await expect(dialog.getByLabel("MEMORY.md")).not.toHaveValue("只在当前窗口中保留");
  await page.keyboard.press("Escape");
  await expect(page.locator(".desk-map-details #node-insp-title")).toBeVisible();
  await button("收起详情").click();
  await expect(page.locator(".desk-resources")).toHaveCount(0);
  await button("返回对话").click();
  await button("设置").click();
  await tab("本机 Agent").click();
  await expect(dialog.getByRole("button", {name:"默认 Agent"})).toContainText("Codex");
});

test("chat rail, message chrome and run details preserve the current draft", async ({page, engine:{url}}) => {
  const start = Date.UTC(2026, 0, 1);
  await page.emulateMedia({reducedMotion:"reduce", colorScheme:"dark"});
  await page.route("**/bot-home", async route => {
    const response = await route.fetch();
    const data = await response.json();
    const session_id = data.bots.find((b:{id:string}) => b.id === data.bot_id).home_session_id;
    data.timeline = Array.from({length:8}, (_,i) => ({
      id:"turn-"+i, session_id, cursor:i+1, status:"completed",
      prompt:"提问 "+i, summary:"已检查 **文档**\n\n"+ "path/".repeat(65),
      created_at:new Date(start+i*60000).toISOString(), finished_at:new Date(start+i*60000+18000).toISOString(),
    })).reverse();
    await route.fulfill({response,json:data});
  });
  await page.route("**/api/agent/runs/turn-1", route=>route.fulfill({json:{
    run:{id:"turn-1"}, spans:Array.from({length:8},(_,i)=>({id:String(i),name:"read-"+i,duration_ms:125,status:"ok"})),
  }}));
  await page.goto(url);
  const draft = page.getByRole("textbox",{name:"任务描述"});
  await draft.fill("尚未发送");
  const ticks = page.getByRole("navigation",{name:"消息导航"}).getByRole("button");
  await expect(ticks).toHaveCount(8);
  await ticks.nth(1).focus();
  await expect(ticks.nth(1).locator("span")).toBeVisible();
  await ticks.nth(1).click();
  const turn = page.locator('[data-run="turn-1"]');
  await expect(turn).toBeInViewport();
  const next = page.locator('[data-run="turn-2"]');
  const top = () => next.evaluate(el => el.getBoundingClientRect().top);
  const before = await top();
  await turn.locator(".desk-user").hover();
  await expect(turn.locator(".chat-actions").first()).toHaveCSS("opacity","1");
  expect(await top()).toBe(before);
  await turn.getByRole("button",{name:"已用时 18s"}).click();
  await expect(turn.locator(".chat-preview")).toContainText("read-7");
  await turn.getByText("显示更多").click();
  await expect(turn.locator(".chat-preview")).toHaveCount(0);
  await page.getByRole("button",{name:"项目记忆",exact:true}).click();
  await page.getByRole("button",{name:"返回对话",exact:true}).click();
  await expect(turn.getByText("收起",{exact:true})).toBeVisible();
  await expect(draft).toHaveText("尚未发送");
  await page.getByRole("button", { name: "切换资源栏", exact: true }).click();
  for (const [width,height] of [[1024,680],[1440,900]]) {
    await page.setViewportSize({width,height});
    for (const colorScheme of ["light","dark"] as const) {
      await page.emulateMedia({colorScheme});
      await expect(page.locator(".desk-main .chat-bar")).toHaveAttribute("data-compact", String(width === 1024));
      const sizes = await page.evaluate(() =>
        [document.documentElement,...document.querySelectorAll(".desk-scroll,.chat-bar")].map(el=>el.scrollWidth-el.clientWidth));
      expect(sizes).toEqual([0,0,0]);
    }
  }
});

test("P3 verified rule adoption, new session, drift and lossless canvas round trip", async ({
  page, request, engine: { url, root },
}) => {
  const repo = await memoryRepo(request, url, root);
  const api = url + "/api/canvases/empty_m2";
  const file = join(repo, "boot.py");
  const seed = await request.post(api + "/nodes", { data: {
    kind: "decision", title: "订单校验入口", content: "订单校验从 boot.py 开始", expected_rev: 0,
    attachments: [{ type: "code_ref", uri: file, title: "boot.py" }],
  } });
  await expect(seed).toBeOK();
  const node = (await seed.json()).node;
  const task = await verifiedTask(request, url, node.id);
  await expect(await request.post(task + "/memory-candidates/generate", { data: { items: [
    { kind: "constraint", title: "订单拒绝规则", content: "订单冲突必须覆盖原订单。" },
  ] } })).toBeOK();
  await page.goto(url);
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const candidate = (text: string) => page.locator(".chat-memory").filter({ hasText: "建议记住：" + text });
  const rejected = candidate("订单冲突必须覆盖原订单");
  await rejected.getByText("忽略").click();
  await expect(rejected).toHaveCount(0);
  const proposal = candidate("订单冲突必须返回原订单");
  await proposal.getByText(/建议记住/).click();
  await expect(proposal.locator(".chat-detail")).toContainText(/[a-f0-9]{40}/);
  await proposal.getByText("采纳").click();
  await expect(page.getByText(/已记住 · v1/)).toBeVisible();
  await writeFile(file, "changed\n");
  const fresh = await request.post(api + "/coding/runs", { data: {
    coding_agent: "codex", permission_mode: "read-only", model: "basic", transport: "app-server",
    prompt: "订单冲突", auto_sync_drift: false,
  } });
  await expect(fresh).toBeOK();
  const next = await fresh.json();
  const read = async () => (await (await request.get(url + "/api/agent/runs/" + next.run_id)).json()).run;
  await expect.poll(async () => (await read()).status).toBe("completed");
  expect((await read()).memory_hits.map((h: { title: string }) => h.title).sort())
    .toEqual(["订单冲突必须返回原订单。", "订单校验入口"].sort());

  await button("权限").click();
  await page.getByRole("menuitemradio", { name: "询问" }).click();
  await page.getByRole("button", { name: /^选择模型，/ }).click();
  await page.getByLabel("搜索模型").fill("p2-native"); await button("使用自定义模型 “p2-native”").click();
  const draft = page.getByLabel("任务描述", { exact: true });
  await draft.fill("P2 original 核对订单冲突");
  await button("运行").click();
  const turn = page.locator(".desk-story article").filter({ hasText: "P2 delivery" });
  await expect(turn.getByRole("button", { name: /参考了 2 条项目记忆/ })).toBeVisible();
  const status = turn.getByRole("button", { name: /已用时/ });
  const diff = turn.locator(".chat-stat");
  await turn.getByRole("button", {name:"引用详情"}).click();
  await expect(turn.locator(".chat-detail .chat-drift")).toContainText(/代码漂移 · v1 · .*boot.py/);
  await expect(turn).not.toContainText("覆盖原订单");
  await status.click();
  await diff.click();
  const note = async (text: string) => {
    await turn.locator(".chat-code").last().click();
    await page.getByLabel("行批注", { exact: true }).fill(text);
    await button("暂存批注").click();
  };
  await note("attached");
  await turn.getByRole("button", { name: /带入输入框/ }).click();
  await note("staged");
  await draft.fill("保留未发送草稿");
  const scroll = page.locator(".desk-log > .desk-scroll");
  const top = () => scroll.evaluate(el => el.scrollTop);
  const overflow = async () => {
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
    const widths = await page.locator(".chat-memory:visible, .desk-log:visible, .desk-linked-canvas:visible")
      .evaluateAll(els => els.map(el => el.scrollWidth - el.clientWidth));
    expect(Math.max(...widths)).toBe(0);
  };
  for (const width of [1024, 1440]) for (const colorScheme of ["dark", "light"] as const) {
    await page.setViewportSize({ width, height: width === 1024 ? 680 : 900 });
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    const link = turn.getByRole("button", { name: "订单校验入口" });
    await link.evaluate(el => el.scrollIntoView({block:"center"}));
    await overflow();
    const before = await top();
    expect(before).toBeGreaterThan(0);
    await link.click();
    const selected = page.locator(".react-flow__node.selected");
    await expect(selected).toHaveAttribute("data-id", node.id);
    await expect(selected).toBeInViewport();
    await overflow();
    await button("返回对话").click();
    await expect.poll(top).toBe(before);
    for (const panel of [turn.getByRole("button", {name:"引用详情"}), status, diff]) await expect(panel).toHaveAttribute("aria-expanded", "true");
    await expect(draft).toHaveText("保留未发送草稿");
    await expect(button("orders.py:9 ×")).toBeVisible();
    await expect(turn.locator(".chat-notes")).toContainText("staged");
    await expect(turn.locator(".chat-notes")).toContainText("attached");
    await overflow();
  }
});
