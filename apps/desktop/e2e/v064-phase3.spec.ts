import { expect, test, type Page } from "@playwright/test";
import { mkdir, rm } from "node:fs/promises";
import { startComposerServer } from "./composerServer";

const shots = "/tmp/mcv064-p3-shots";
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const editor = (page: Page) => page.locator(".desk-main .mc-prompt:visible").first();

async function shot(page: Page, name: string) {
  await mkdir(shots, { recursive: true });
  await page.mouse.move(8, 8);
  await page.screenshot({ path: shots + "/" + name + ".png", animations: "disabled" });
}

async function open(page: Page, server: Awaited<ReturnType<typeof startComposerServer>>) {
  page.setDefaultTimeout(8000);
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  expect(await page.request.post(server.url + "/api/workspace/bind-repo", {
    data: { repo_root: server.repo },
  })).toBeOK();
  await page.goto(server.url);
  await expect(editor(page)).toBeVisible();
}

async function drop(page: Page, name: string) {
  const transfer = await page.evaluateHandle(async name => {
    const canvas = document.createElement("canvas");
    canvas.width = 840;
    canvas.height = 440;
    const ctx = canvas.getContext("2d")!;
    const tokens = getComputedStyle(document.documentElement);
    ctx.fillStyle = tokens.getPropertyValue("--color-surface");
    ctx.fillRect(0, 0, 840, 440);
    ctx.fillStyle = tokens.getPropertyValue("--color-ink-primary");
    ctx.font = "bold 32px sans-serif";
    ctx.fillText("MemCanvas   /   " + (name === "review.png" ? "Workspace" : "Timeline"), 50, 75);
    ctx.font = "26px sans-serif";
    for (const [i, text] of ["消息选择与引用", "队列顺序与编辑", "截图标注与上传"].entries()) {
      ctx.fillText(text, 60, 165 + i * 90);
      ctx.fillRect(398, 146 + i * 90, 320 - i * 76, 15);
    }
    const blob = await new Promise<Blob>(resolve => canvas.toBlob(b => resolve(b!)));
    const dt = new DataTransfer();
    dt.items.add(new File([blob], name, {type: "image/png"}));
    return dt;
  }, name);
  const transcript = page.locator(".desk-story").first();
  await transcript.dispatchEvent("dragenter", {dataTransfer: transfer});
  await expect(page.locator(".mc-chat-pane > .mc-drop-overlay")).toBeVisible();
  await transcript.dispatchEvent("drop", {dataTransfer: transfer});
  await expect(page.locator(".mc-drop-overlay")).toHaveCount(0);
  await transfer.dispose();
}

test("selection, pane uploads, annotation and persisted queue order", async ({ page }) => {
  test.setTimeout(75000);
  const server = await startComposerServer();
  const errors: string[] = [];
  page.on("pageerror", e => errors.push(e.message));
  try {
    await open(page, server);
    const field = editor(page);
    await field.fill("ORCA_WAIT 请检查界面交互并给出修改建议");
    await button(page, "运行").click();
    const message = page.locator("[data-message]").filter({ hasText: "请检查界面交互" }).first();
    await expect(page.locator(".desk-story")).toContainText("ready");
    await expect(message).toBeVisible();
    await message.locator(".desk-user").evaluate(el => {
      const node = el.firstChild!;
      const range = new Range();
      range.setStart(node, 10);
      range.setEnd(node, node.textContent!.length);
      window.getSelection()!.removeAllRanges();
      window.getSelection()!.addRange(range);
    });
    const quote = button(page, "加入对话");
    await expect(quote).toBeVisible();
    expect(await quote.evaluate(el => !el.closest(".mc-chat-pane"))).toBe(true);
    await quote.click();
    const strip = page.locator(".mc-reply-strip");
    await expect(strip).toContainText("请检查界面交互");
    await expect(field).toHaveText("");
    await strip.getByText("正在回复", {exact:false}).click();
    await expect(message).toHaveAttribute("data-reply-highlight", "true");
    await field.fill("先检查键盘导航");
    await drop(page, "review.png");
    await expect(page.locator(".mc-att-number")).toHaveText("#1");
    const queued = page.waitForRequest(r => r.url().endsWith("/queue") && r.method() === "POST");
    await field.press("Enter");
    expect((await queued).postDataJSON().prompt).toContain("> 请检查界面交互");
    await expect(strip).toHaveCount(0);
    const rows = page.locator(".mc-queue-row");
    await expect(rows).toHaveCount(1);
    await field.fill("再核对深色主题下的对比度");
    await field.press("Enter");
    await expect(rows).toHaveCount(2);
    const reorder = () => page.waitForResponse(r => r.url().endsWith("/queue/reorder"));
    let response = reorder();
    await rows.first().locator(".mc-queue-grip").dragTo(rows.last());
    expect((await response).ok()).toBe(true);
    await expect(rows.first()).toContainText("深色主题");
    await page.reload();
    await expect(rows.first()).toContainText("深色主题");
    response = reorder();
    await rows.first().locator(".mc-queue-grip").press("Alt+ArrowDown");
    expect((await response).ok()).toBe(true);
    await page.reload();
    await expect(rows.first()).toContainText("键盘导航");
    await message.hover();
    await message.getByLabel("引用回复").click();
    await field.fill("请对照两张截图复核");
    await expect(field).not.toContainText("> ");
    await page.route("**/composer-attachments", route => route.fulfill({status: 503, body: "offline"}), {times: 1});
    await drop(page, "review.png");
    await button(page, "重试").click();
    await expect(page.locator(".mc-att-number")).toHaveText("#1");
    await drop(page, "timeline.png");
    await expect(page.locator(".mc-att-number")).toHaveText(["#1", "#2"]);
    await expect(field.locator('[data-pill="imageRef"]')).toHaveText(["#1", "#2"]);
    await page.reload();
    await expect(strip).toBeVisible();
    await expect(page.locator(".mc-att-number")).toHaveText(["#1", "#2"]);
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({colorScheme, reducedMotion:"reduce"});
      await page.evaluate(t => document.documentElement.setAttribute("data-theme", t), colorScheme);
      for (const [width,height] of [[1440,900],[1024,680],[320,680]]) {
        if (width === 320) await button(page, "切换侧栏").click();
        await page.setViewportSize({width,height});
        await expect(strip).toBeVisible();
        await expect.poll(() => page.evaluate(() => Math.max(document.documentElement.scrollWidth - innerWidth,
          ...Array.from(document.querySelectorAll(".mc-chat-pane,.mc-chat-dock,.mc-queue-card,.mc-queue-row,.mc-reply-strip,.mc-pill-bar,.chat-box,.mc-prompt"),
            el => el.scrollWidth - el.clientWidth)))).toBe(0);
        if (width === 1440) await shot(page, "reply-queue-1440-" + colorScheme);
        if (width === 320 && colorScheme === "dark") await shot(page, "phase3-narrow-320-dark");
      }
      await page.setViewportSize({width:1440,height:900});
      await button(page, "切换侧栏").click();
    }
    await rows.first().hover();
    await rows.first().getByLabel("编辑排队消息").click();
    const edit = page.getByRole("textbox", {name:"编辑排队消息"});
    await edit.fill("先检查键盘导航");
    await edit.press("Shift+Enter");
    await page.keyboard.insertText("再记录焦点顺序");
    await page.keyboard.down("Control");
    await expect(rows.first()).toHaveAttribute("data-steer-target", "true");
    await shot(page, "queue-multiline-edit-1440-dark");
    await page.keyboard.up("Control");
    const patch = page.waitForResponse(r => r.url().includes("/queue/") && r.request().method() === "PATCH");
    await edit.press("Enter");
    expect(await (await patch).json()).toMatchObject({prompt:"先检查键盘导航\n再记录焦点顺序", attachments:[{name:"review.png"}]});
    await page.locator(".mc-att-open").first().click();
    await button(page, "标注").click();
    const canvas = page.getByRole("dialog").locator("canvas");
    await expect.poll(() => canvas.evaluate(el => (el as HTMLCanvasElement).width)).toBe(840);
    const box = (await canvas.boundingBox())!;
    for (const [x,y,w,h] of [[.045,.255,.285,.17],[.45,.48,.36,.12]]) {
      await page.mouse.move(box.x+x*box.width, box.y+y*box.height);
      await page.mouse.down();
      await page.mouse.move(box.x+(x+w)*box.width, box.y+(y+h)*box.height, {steps: 6});
      await page.mouse.up();
    }
    await shot(page, "image-annotator-1440-dark");
    await button(page, "保存标注副本").click();
    await expect(page.locator(".mc-att-number")).toHaveText(["#1", "#2", "#3"]);
    await expect(page.locator(".mc-pill-bar")).toContainText("review-annotated.png");
    expect(errors).toEqual([]);
  } finally {
    server.child.kill();
    await rm(server.root, {recursive:true, force:true});
  }
});

for (const claude of [false, true]) test((claude ? "Claude" : "Codex") + " decline and screenshot answer", async ({page}) => {
  const server = await startComposerServer();
  try {
    await open(page, server);
    if (claude) {
      await page.getByRole("button", {name:/^选择模型，/}).click();
      await button(page, "Claude Code").click();
      await button(page, "Claude Sonnet").click();
    }
    await button(page, "权限").click();
    await page.getByRole("menuitemradio", {name:/询问/}).click();
    await editor(page).fill("PHASE3_REVIEW 请确认文档变更");
    await button(page, "运行").click();
    await button(page, claude ? "拒绝" : "添加本地备注").click();
    const note = page.getByRole("textbox", { name: claude ? /发给 Agent/ : /仅保存在本地/ });
    await note.fill("只检查文档");
    if (claude) await shot(page, "approval-decline-note-1440-dark");
    await button(page, "确认拒绝").click();
    const card = page.locator(".mc-docked-card");
    await expect(card).toContainText("请附带界面截图");
    await card.locator("input[type=file]").setInputFiles({
      name:"review.png", mimeType:"image/png", buffer:await page.screenshot(),
    });
    await expect(card).toContainText("review.png");
    await button(page, "收起查看对话").click();
    await button(page, "展开处理").click();
    await expect(card.getByLabel("移除附件 review.png")).toBeVisible();
    if (claude) await shot(page,"approval-question-dock-1440-dark");
    await button(page, "提交选择").click();
    await expect(page.locator(".desk-story")).toContainText(claude ? "Claude 完成" : "done!");
  } finally {
    server.child.kill();
    await rm(server.root, {recursive:true, force:true});
  }
});

test("independent session quotes selected text on launch and live steer", async ({page}) => {
  const server = await startComposerServer();
  try {
    await open(page,server);
    await page.locator(".desk-side").getByText("检查界面", {exact:true}).click();
    const pane = page.locator(".mc-chat-pane").filter({has:page.locator('[data-thread="alpha"]')});
    const field = pane.locator(".mc-prompt");
    await field.fill("ORCA_MIX 对照修改方案");
    await field.press("Enter");
    await expect(pane.locator("[data-message]").last()).toContainText("Codex 混编完成");
    const source = pane.locator(".desk-user").first();
    await source.click();
    await source.evaluate(el => {
      const node = el.firstChild!;
      window.getSelection()!.setBaseAndExtent(node,9,node,node.textContent!.length);
    });
    await button(page,"加入对话").click();
    await expect(pane.locator(".mc-reply-strip")).toContainText("对照修改方案");
    await field.fill("ORCA_WAIT 复核");
    const run = page.waitForRequest(r => r.url().endsWith("/coding/runs") && r.method() === "POST");
    await field.press("Enter");
    expect((await run).postDataJSON().prompt).toContain("> 对照修改方案");
    await expect(pane.locator(".mc-reply-strip")).toHaveCount(0);
    await expect(pane.getByRole("button",{name:"停止",exact:true})).toBeVisible();
    await source.hover();
    await pane.getByLabel("引用回复").first().click();
    await field.fill("保留原有文档");
    await page.keyboard.down("Control");
    await expect(pane.getByRole("button",{name:"补充指令",exact:true})).toBeVisible();
    await page.keyboard.up("Control");
    const steer = page.waitForRequest(r => r.url().endsWith("/steer"));
    await field.press("Control+Enter");
    expect((await steer).postDataJSON().text).toContain("> ORCA_MIX 对照修改方案");
    await expect(pane.locator(".mc-reply-strip")).toHaveCount(0);
  } finally {
    server.child.kill();
    await rm(server.root,{recursive:true,force:true});
  }
});
