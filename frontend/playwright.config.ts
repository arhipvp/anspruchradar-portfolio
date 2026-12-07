import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e", fullyParallel: true, forbidOnly: !!process.env.CI,
  retries: 0, workers: 2, reporter: "list", timeout: 30000,
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8080", browserName: "chromium", trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { viewport: { width: 1280, height: 900 } } },
    { name: "mobile", use: { viewport: { width: 360, height: 800 } } }
  ]
});
