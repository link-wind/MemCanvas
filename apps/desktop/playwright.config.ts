import { existsSync } from "node:fs";
import { defineConfig } from "@playwright/test";

const useLocalChrome =
  process.platform === "darwin" &&
  process.env.PLAYWRIGHT_USE_BUNDLED_CHROMIUM !== "1" &&
  existsSync("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome");

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  workers: 1,
  use: {
    browserName: "chromium",
    channel: useLocalChrome ? "chrome" : undefined,
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
  },
});
