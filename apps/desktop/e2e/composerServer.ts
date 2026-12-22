import { offlineCli } from "./offlineCli";
import { execFileSync, spawn } from "node:child_process";
import { mkdtemp, realpath, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const desktop = fileURLToPath(new URL("../", import.meta.url));

export async function startComposerServer() {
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
        MEMCANVAS_USER_SKILLS_DIRS: join(root, "user-skills"),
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

