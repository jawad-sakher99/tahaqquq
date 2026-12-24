import { checkPage, expect, remember, settled, test } from "../support.ts";
import { startServer } from "../server.ts";

test.use({ baseURL: "http://localhost:28111" });
test.describe.configure({ timeout: 180_000 });

let stop: (() => Promise<void>) | undefined;
test.beforeAll(async () => {
  stop = await startServer({
    port: 28111,
    database: "tahaqquq_e2e_demo",
    demo: true,
  });
  // The worker makes the first data after the start. Until then the demo answers that it is being prepared.
  await expect
    .poll(
      async () =>
        (
          await fetch("http://localhost:28111/api/auth/demo", {
            method: "POST",
          })
        ).status,
      {
        timeout: 20_000,
      },
    )
    .toBeLessThan(300);
});
test.afterAll(() => stop?.());

const banner = /Demo data only/;

test("a visitor opens the demo without an account and tries the whole flow", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText(banner)).toBeVisible();
  await page.getByRole("banner").getByRole("link", { name: "Sign in" }).click();
  await expect(page.getByLabel("Password")).toHaveCount(0);
  await page.getByRole("button", { name: "Open the demo" }).click();
  await expect(page.getByText(/^30\.000 JOD collected/).first()).toBeVisible({
    timeout: 20_000,
  });
  await expect(page.getByText(banner)).toBeVisible();

  await page.getByRole("link", { name: "Statements" }).click();
  // A visitor must have no way to add a real statement.
  await expect(page.getByRole("button", { name: "Use this statement" })).toHaveCount(2);
  await expect(page.locator("input[type=file]")).toHaveCount(0);
  for (const name of ["Statement in English", "Statement in Arabic"]) {
    await page
      .getByRole("listitem")
      .filter({ hasText: name })
      .getByRole("button", { name: "Use this statement" })
      .click();
    await page.getByRole("button", { name: "Check the rows" }).click();
    await page.getByRole("button", { name: /^Import \d/ }).click();
    await expect(page.getByText(/rows? w(as|ere) imported\./)).toBeVisible({
      timeout: 20_000,
    });
    await page.getByRole("button", { name: "Back to statements" }).click();
  }
  await page.getByRole("link", { name: "Review" }).click();
  await expect(page.getByText(banner)).toBeVisible();
  await expect(page.locator("#review-transfer")).toBeVisible();
});

test.describe("what the demo refuses", () => {
  test.use({ allowedErrors: /status of 403/ });

  test("is explained in words", async ({ page }) => {
    await page.goto("/sign-in");
    await page.getByRole("button", { name: "Open the demo" }).click();
    await page.getByRole("link", { name: "Collections" }).click();
    await expect(page.getByRole("heading", { name: "Collections", level: 1 })).toBeVisible();
    await page
      .getByRole("main")
      .getByRole("link", { name: /Sample workshop/ })
      .click();
    await page.getByRole("button", { name: "Add payer" }).click();
    await page.getByLabel("Name", { exact: true }).fill("Someone Real");
    await page.getByLabel("Price").selectOption({ index: 1 });
    await page.getByRole("button", { name: "Add payer" }).click();
    await expect(page.getByText("This is switched off in the public demo.")).toBeVisible();
    await expect(page.getByRole("link", { name: "Integrations" })).toHaveCount(0);
  });
});

for (const language of ["en", "ar"] as const) {
  test(`the banner fits a phone in ${language}`, async ({ page, context }) => {
    await remember(context, { language });
    await page.setViewportSize({ width: 360, height: 740 });
    for (const path of ["/", "/sign-in", "/sign-up"]) {
      await page.goto(path);
      await settled(page);
      await expect(page.getByRole("note")).toBeVisible();
      await checkPage(page, path, language);
    }
    await page.goto("/sign-in");
    await page.getByRole("main").getByRole("button").click();
    await page.waitForURL(/dashboard/);
    await settled(page);
    await expect(page.getByRole("note")).toBeVisible();
    await checkPage(page, "dashboard", language);
    await page.goto(page.url().replace("dashboard", "imports"));
    await settled(page);
    await checkPage(page, "imports", language);
  });
}
