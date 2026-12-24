import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests",
  // Pictures for the README change files of the repository, so they are only taken when asked for.
  testIgnore: process.env.E2E_SCREENSHOTS ? [] : "screenshots.spec.ts",
  globalSetup: "./global-setup.ts",
  // One browser at a time: this also runs on a laptop with little memory.
  workers: 1,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  use: {
    baseURL: "http://localhost:28110",
    // The installed Chrome with a new empty profile. E2E_CHANNEL=chromium uses Playwright's own browser.
    channel: process.env.E2E_CHANNEL ?? "chrome",
    headless: true,
    locale: "en-GB",
    timezoneId: "Asia/Amman",
    viewport: { width: 1280, height: 800 },
    actionTimeout: 10_000,
    screenshot: "only-on-failure",
  },
});
