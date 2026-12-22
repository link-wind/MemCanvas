import { join } from "node:path";
import { fileURLToPath } from "node:url";

// Explicit overrides also suppress the macOS fallback search outside PATH.
export function offlineCli(root: string, claude = false) {
  const missing = join(root, "not-installed");
  return {
    HOME: root,
    CODEX_HOME: join(root, ".codex"),
    MEMCANVAS_MODEL_CACHE_PATH: join(root, "cache", "catalog.sqlite3"),
    MEMCANVAS_CODEX_BIN: fileURLToPath(new URL("./fixtures/codex_cli.py", import.meta.url)),
    MEMCANVAS_CLAUDE_BIN: claude ? fileURLToPath(new URL("./fixtures/claude_cli.py", import.meta.url)) : missing,
    MEMCANVAS_GEMINI_BIN: missing,
    MEMCANVAS_AGY_BIN: missing,
    MEMCANVAS_DSH_BIN: missing,
    MEMCANVAS_CUSTOM_BIN: missing,
    PYTHONDONTWRITEBYTECODE: "1",
  };
}
