import { expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";

type Probe = {
  page: Page;
  start: (session: string, prompt: string) => Promise<string>;
  root: string;
  requests: string[];
  pid: number;
  width: number;
};

// MC_DUAL_LOAD=1 adds two local processes to the existing isolated Bot Home fixture.
// Use the same browser controls as the user. Include Playwright time plus two
// animation frames after each operation, rather than timing a store update.
export async function measureDualLoad({ page, start, root, requests, pid, width }: Probe) {
  const split = page.locator(".desk-dual");
  await page.locator(".desk-tabs").getByRole("button", { name: "并排查看" }).click();
  const selectors = ["alpha", "beta"].map(id => '[data-thread="' + id + '"]');
  const logs = selectors.map(selector => split.locator(selector));
  const panes = selectors.map(selector => split.locator("section").filter({ has: page.locator(selector) }).first());
  const fields = panes.map(pane => pane.locator(".mc-prompt").last());
  const runs = [await start("alpha", "压力 A"), await start("beta", "验证压力 B")];
  await panes[1].getByText("继续", { exact: true }).click();
  await panes[1].getByRole("button", { name: "提交选择" }).click();
  await expect(panes[1].getByRole("button", { name: "提交选择" })).toHaveCount(0);
  for (const field of fields) await field.fill("");

  const snapshot = async () => ({
    rssKiB: Number(execFileSync("ps", ["-o", "rss=", "-p", String(pid)], { encoding: "utf8" })),
    ...await page.evaluate(() => ({
      heapBytes: (performance as Performance & { memory?: { usedJSHeapSize: number } }).memory?.usedJSHeapSize,
      domNodes: document.getElementsByTagName("*").length,
    })),
  });
  const initial = await snapshot();
  await writeFile(join(root, "start-streams"), "");
  for (const [i, log] of logs.entries()) await expect(log).toContainText(i ? "B00400" : "A00400");
  const anchor = await logs[0].evaluate(el => {
    el.scrollTop = 137;
    return el.scrollTop;
  });
  expect(anchor).toBe(137);

  const drafts = ["", ""];
  const switches: number[] = [];
  const inputs: number[] = [];
  const painted = () => page.evaluate(() =>
    new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  for (let i = 0; i < 100; i++) {
    const side = Math.floor(i / 2) % 2;
    const restore = i % 2 === 1;
    const button = panes[side].getByRole("button", { name: restore ? "恢复分屏" : "聚焦" });
    const t = performance.now();
    await button.press("Enter");
    await painted();
    expect(await logs[1 - side].isVisible()).toBe(restore);
    switches.push(+(performance.now() - t).toFixed(2));

    const letter = side ? "b" : "a";
    drafts[side] += letter;
    const tick = performance.now();
    await fields[side].pressSequentially(letter);
    await painted();
    expect(await fields[side].textContent()).toBe(drafts[side]);
    inputs.push(+(performance.now() - tick).toFixed(2));
  }
  const active = await snapshot();
  const counts: number[] = [];
  for (const [i, log] of logs.entries()) {
    const prefix = i ? "B" : "A";
    await expect(log).toContainText(prefix + "10000", { timeout: 40000 });
    const rows = (await log.textContent())!.match(/[AB]\d{5}/g) ?? [];
    expect(rows.length).toBe(10000);
    expect(rows.every((r, n) => r === prefix + String(n + 1).padStart(5, "0"))).toBe(true);
    counts.push(rows.length);
  }
  const endAnchor = await logs[0].evaluate(el => el.scrollTop);
  expect(endAnchor).toBe(anchor);
  await expect.poll(() => logs[1].evaluate(el => el.scrollHeight - el.scrollTop - el.clientHeight))
    .toBeLessThan(2);
  const full = await snapshot();
  await writeFile(join(root, "finish-streams"), "");
  for (const [i, log] of logs.entries()) {
    await expect(log).toContainText(i ? "B 输出结束" : "A 输出结束");
    await expect(fields[i]).toHaveText(drafts[i]);
  }
  const subscriptions = runs.map(id => requests.filter(p => p.endsWith("/" + id + "/events")).length);
  expect(subscriptions).toEqual([1, 1]);
  expect(requests.filter(p => runs.some(id => p.endsWith("/" + id + "/answer"))))
    .toEqual(["/api/agent/runs/" + runs[1] + "/answer"]);
  const settled = await snapshot();
  const p95 = (values: number[]) => [...values].sort((a, b) => a - b)[94];
  return JSON.stringify({
    width, counts, subscriptions, anchor, endAnchor, initial, active, full, settled,
    switchP95Ms: p95(switches), inputP95Ms: p95(inputs), switches, inputs,
  }, null, 2);
}
