import { test, expect } from "@playwright/test";
import { mkdir, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { startComposerServer } from "./composerServer";

test("v0.64 inline references, plain Markdown, durable drafts and Portal geometry", async ({page, request}) => {
  test.setTimeout(90000);
  const { root, repo, url, child } = await startComposerServer();
  const shots = "/tmp/mcv064-p2-shots";
  const shot = async (name: string) => {
    await page.mouse.move(10, 10);
    await page.screenshot({ path: join(shots, name + ".png"), animations: "disabled" });
  };
  const theme = async (colorScheme: "dark" | "light") => {
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await page.evaluate(t => document.documentElement.setAttribute("data-theme", t), colorScheme);
  };
  const editor = page.getByRole("textbox", { name: "任务描述", exact: true });
  const menu = page.locator(".mc-completions");
  const option = (name: RegExp) => menu.getByRole("option", { name });
  const above = async () => {
    await expect(menu).toBeVisible();
    await expect.poll(() => page.evaluate(() => Math.max(0,
      document.querySelector(".mc-completions")!.getBoundingClientRect().bottom -
      document.querySelector(".chat-box")!.getBoundingClientRect().top))).toBe(0);
  };
  const paste = (text: string) => editor.evaluate((el, data) => {
    const dt = new DataTransfer();
    dt.setData("text/plain", data);
    el.dispatchEvent(new ClipboardEvent("paste", {clipboardData: dt, bubbles: true, cancelable: true}));
  }, text);
  const errors: string[] = [];
  page.on("pageerror", e => errors.push(e.message));
  try {
    await mkdir(shots, {recursive: true});
    for (const [dir, name, description] of [
      [join(repo, ".codex/skills"), "scan-ui", "检查组件布局与键盘交互"],
      [join(root, "user-skills"), "summarize", "提炼变更要点与测试建议"],
    ]) {
      await mkdir(join(dir, name), {recursive: true});
      await writeFile(join(dir, name, "SKILL.md"), "---\nname: " + name + "\ndescription: " + description + "\n---\n");
    }
    await mkdir(join(repo, "src"));
    await writeFile(join(repo, "src/AgentModelPopover.tsx"), "export const review = true;");
    expect(await request.post(url + "/api/workspace/bind-repo", {data:{repo_root:repo}})).toBeOK();
    const canvas = await (await request.get(url + "/api/canvases/desk")).json();
    expect(await request.post(url + "/api/canvases/desk/nodes", {data: {
      expected_rev:canvas.canvas.working_rev, kind:"decision", title:"键盘交互约定", content:"浮层不遮挡输入区。",
    }})).toBeOK();
    const workspace_dir = (await (await request.get(url + "/api/workspace")).json()).workspace_dir;
    const botUrl = url + "/api/canvases/desk/bot-home";
    const { workspace_id, bot_id } = await (await request.post(botUrl, {data: {workspace_dir}})).json();
    for (const session_id of ["alpha", "beta"]) {
      expect(await request.post(botUrl, {data: {workspace_dir, workspace_id, bot_id, session_id, action:"link"}})).toBeOK();
    }
    await page.goto(url);
    await expect(editor).toBeVisible();
    await editor.fill("/s");
    await expect(menu.getByText("命令", {exact:true})).toBeVisible();
    await expect(menu.getByText("技能", {exact:true})).toBeVisible();
    await expect(option(/scan-ui/)).toContainText("项目");
    await expect(option(/summarize/)).toContainText("用户");
    for (const mode of ["light", "dark"] as const) {
      await theme(mode);
      await above();
      await shot("slash-skills-1440-" + mode);
    }
    await editor.press("Escape");
    await editor.fill("@");
    await expect(option(/键盘交互约定/)).toBeVisible();
    await editor.press("ArrowDown");
    await editor.press("ArrowRight");
    await expect(option(/主对话/)).toBeVisible();
    await above();
    await shot("at-bot-drilldown-1440-dark");
    await option(/检查界面/).click();
    await expect(editor).toContainText("@[Scout · 检查界面](session:alpha)");
    await editor.fill("@");
    await editor.press("ArrowDown");
    await editor.press("ArrowRight");
    await editor.press("ArrowLeft");
    await expect(option(/键盘交互约定/)).toBeVisible();
    await editor.fill("@amp");
    const file = option(/AgentModelPopover/);
    await expect(file.locator("mark")).toHaveCount(3);
    await above();
    await shot("at-fuzzy-1440-dark");
    await file.click();
    const pills = editor.locator("[data-pill]");
    await expect(pills).toHaveCount(1);
    await editor.press("Backspace");
    await expect(pills).toHaveCount(0);
    await editor.fill("请审查 @amp");
    await option(/AgentModelPopover/).click();
    await page.keyboard.insertText(" /scan");
    await option(/scan-ui/).click();
    await page.keyboard.insertText(" @键盘");
    await option(/键盘交互约定/).click();
    const logs = "INFO component selected in editor\n".repeat(550);
    await paste(logs);
    await expect(pills).toHaveCount(4);
    await editor.press("Shift+ArrowLeft");
    const copied = await editor.evaluate(el => {
      const data = new DataTransfer();
      el.dispatchEvent(new ClipboardEvent("copy", {clipboardData:data, bubbles:true, cancelable:true}));
      return data.getData("text/plain");
    });
    expect(copied).toBe(logs);
    await editor.press("ArrowRight");
    await editor.press("Shift+Enter");
    await paste("```ts\nconst mode = 'review'\n```\n- [ ] 验证快捷键和输入法");
    await expect(editor.locator(".mc-md-language")).toHaveText("ts");
    await editor.locator(".mc-md-task").click();
    await expect(editor.locator(".mc-md-marker")).toHaveText("[x]");
    await page.reload();
    await expect(pills).toHaveCount(4);
    for (const type of ["fileRef","skillRef","memoryRef","pastedText"]) {
      await expect(editor.locator('[data-pill="' + type + '"]')).toBeVisible();
    }
    await expect(editor).not.toContainText("@HEAD:");
    await expect(editor.locator(".mc-md-task")).toBeChecked();
    await editor.getByText("Pasted text", {exact:false}).click();
    await expect(page.getByRole("dialog").locator("pre")).toHaveText(logs);
    await page.getByLabel("关闭预览").click();
    for (const mode of ["dark", "light"] as const) {
      await theme(mode);
      for (const [width,height] of [[1440,900],[1024,680],[320,680]]) {
        if (width === 320) await page.getByRole("button",{name:"切换侧栏"}).click();
        await page.setViewportSize({ width, height });
        await expect(editor).toBeVisible();
        await expect.poll(() => page.evaluate(() => Math.max(document.documentElement.scrollWidth - innerWidth,
          ...Array.from(document.querySelectorAll(".chat-box,.mc-prompt,.chat-bar,.desk-compose"), el => el.scrollWidth - el.clientWidth)))).toBe(0);
        if (width === 1440) await shot("editor-pills-md-1440-" + mode);
        if (width === 320 && mode === "dark") await shot("editor-narrow-320-dark");
      }
      await page.setViewportSize({width:1440,height:900});
      await page.getByRole("button",{name:"切换侧栏"}).click();
    }
    const outgoing = page.waitForRequest(r => r.url().endsWith("/coding/runs") && r.method() === "POST");
    await page.getByRole("button",{name:"运行",exact:true}).click();
    const body = (await outgoing).postDataJSON();
    expect(body.prompt).toContain("请审查 @src/AgentModelPopover.tsx $scan-ui");
    expect(body.prompt).toContain("- [x] 验证快捷键和输入法");
    expect(body.prompt).toContain("@[键盘交互约定](desk@HEAD:");
    expect(body.prompt).not.toContain("Pasted text");
    expect(body.attachments).toHaveLength(1);
    await expect(editor).toHaveText("");
    expect(errors).toEqual([]);
  } finally {
    child.kill("SIGTERM");
    await rm(root, {recursive:true,force:true});
  }
});
