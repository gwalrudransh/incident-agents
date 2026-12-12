import { defineConfig } from "@playwright/test";

// Runs against the compose stack (`make up`); starts the Vite dev server itself.
export default defineConfig({
  testDir: "e2e",
  timeout: 6 * 60_000,
  use: {
    baseURL: "http://localhost:5173",
    launchOptions: process.env.PW_CHROME_PATH ? { executablePath: process.env.PW_CHROME_PATH } : {},
    trace: "retain-on-failure",
    viewport: { width: 1280, height: 760 },
  },
  webServer: { command: "npm run dev", url: "http://localhost:5173", reuseExistingServer: true },
});
