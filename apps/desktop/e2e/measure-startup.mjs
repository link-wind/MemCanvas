// Run after npm run build. Report browser timings separately from native WKWebView.
// node e2e/measure-startup.mjs > startup.json
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { existsSync } from "node:fs";
import { mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const project = fileURLToPath(new URL("../../../", import.meta.url));
const dist = resolve(process.env.MC_TEST_DIST || join(project, "apps/desktop/dist"));
assert(existsSync(join(dist, "index.html")), "Build the desktop frontend first");
const python = join(project, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const sidecar = process.env.MC_TEST_SIDECAR && resolve(process.env.MC_TEST_SIDECAR);
const channel = process.platform === "darwin" && existsSync("/Applications/Google Chrome.app") &&
  process.env.PLAYWRIGHT_USE_BUNDLED_CHROMIUM !== "1" ? "chrome" : undefined;
const root = await mkdtemp(join(await realpath(tmpdir()), "mc-startup-"));
const repo = join(root, "repo");
const env = {
  HOME: root, PATH: process.env.PATH, MEMCANVAS_PROVIDERS_TOML: join(root, "offline.toml"),
  ...(process.platform === "win32" && { SystemRoot: process.env.SystemRoot, USERPROFILE: root }),
};

async function withEngine(fn) {
  const start = performance.now();
  const proc = spawn(sidecar || python, [
    ...(sidecar ? [] : ["-m", "memcanvas_server.main"]),
    "--sidecar", "--port", "0", "--parent-pid", String(process.pid),
    "--workspace", join(root, "workspace"), "--web-dist", dist,
  ], { cwd: root, env, stdio: ["pipe", "pipe", "inherit"] });
  const closed = once(proc, "close");
  const lines = createInterface({ input: proc.stdout });
  const timeout = setTimeout(() => proc.kill(), 30000);
  try {
    for await (const line of lines) {
      if (!line.startsWith("{")) continue;
      const frame = JSON.parse(line);
      if (frame.event !== "ready") continue;
      clearTimeout(timeout);
      assert.equal(frame.host, "127.0.0.1");
      assert(Number.isInteger(frame.port) && frame.port > 0 && frame.port <= 65535);
      return await fn("http://127.0.0.1:" + frame.port, start, performance.now());
    }
    throw new Error("Engine did not send a ready frame");
  } finally {
    clearTimeout(timeout);
    proc.stdin.end();
    const force = setTimeout(() => proc.kill("SIGKILL"), 5000);
    try {
      const [code] = await closed;
      assert.equal(code, 0, "Sidecar did not shut down cleanly");
    } finally {
      clearTimeout(force);
    }
  }
}

async function sample(browser, gitDelayMs) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: "zh-CN" });
  let requests = 0;
  let firstGitReply;
  try {
    await page.route("**/api/workspace/repo-status*", async route => {
      requests++;
      if (gitDelayMs) await delay(gitDelayMs);
      if (!page.isClosed()) await route.continue();
    });
    page.on("response", response => {
      if (new URL(response.url()).pathname === "/api/workspace/repo-status" && response.ok())
        firstGitReply ??= performance.now();
    });
    // Observe the actual DOM transition. Locator polling adds hundreds of ms to short runs.
    await page.addInitScript(() => {
      window.composerFocus = new Promise(resolve => {
        const observer = new MutationObserver(() => {
          const field = document.querySelector(".desk-main .mc-prompt");
          if (!field || field.disabled || field.readOnly || !field.getClientRects().length) return;
          field.focus();
          if (document.activeElement !== field) return;
          observer.disconnect();
          resolve();
        });
        observer.observe(document, { subtree: true, childList: true, attributes: true });
      });
    });
    return await withEngine(async (url, start, ready) => {
      await page.goto(url, { waitUntil: "domcontentloaded" });
      await page.evaluate(() => Promise.race([
        window.composerFocus,
        new Promise((_, reject) => setTimeout(() => reject(Error("Composer unavailable")), 10000)),
      ]));
      await page.keyboard.insertText("测量输入");
      assert.equal(await page.locator(".desk-main .mc-prompt:visible").first().textContent(), "测量输入");
      const typed = performance.now();
      if (!firstGitReply)
        await page.waitForResponse(r => new URL(r.url()).pathname === "/api/workspace/repo-status" && r.ok(),
          { timeout: gitDelayMs + 5000 });
      return {
        gitDelayMs, handshakeMs: Math.round(ready - start), launchToInputMs: Math.round(typed - start),
        readyToInputMs: Math.round(typed - ready), gitRequests: requests, typedBeforeGit: typed < firstGitReply,
      };
    });
  } finally {
    await page.close();
  }
}

try {
  await writeFile(env.MEMCANVAS_PROVIDERS_TOML, '[providers.magpie]\nbase_url="http://127.0.0.1:1/v1"\n');
  execFileSync("git", ["init", "-q", "-b", "main", repo], { env });
  execFileSync("git", ["-C", repo, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
    "commit", "-qm", "Local test fixture", "--allow-empty"], { env });
  await withEngine(async url => {
    for (const [route, body] of [
      ["workspace/bind-repo", { repo_root: repo }], ["canvases", { title: "启动验证" }],
    ]) {
      const r = await fetch(url + "/api/" + route, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
        signal: AbortSignal.timeout(10000),
      });
      assert(r.ok, route + " failed with HTTP " + r.status);
    }
  });
  const browser = await chromium.launch({ channel });
  try {
    const warmup = await sample(browser, 0);
    const samples = [];
    for (const ms of [0, 1200, 0, 1200, 0, 1200, 0, 0]) samples.push(await sample(browser, ms));
    console.log(JSON.stringify({
      engine: sidecar ? "packaged" : "source", browser: browser.version(), warmup, samples,
    }, null, 2));
  } finally {
    await browser.close();
  }
} finally {
  await rm(root, { recursive: true, force: true });
}
