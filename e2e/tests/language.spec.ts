import { busyClub, checkPage, expect, settled, test } from "../support.ts";

const html = "html";

for (const [locale, language] of [
  ["ar-JO", "ar"],
  ["en-US", "en"],
  ["fr-FR", "en"],
] as const) {
  test.describe(`a browser in ${locale}`, () => {
    test.use({ locale, viewport: { width: 360, height: 740 } });

    test("opens the payer page in the right language, and every other page in English", async ({ owner }) => {
      const { page, api, context } = owner;
      const { adam } = await busyClub(api);
      await context.clearCookies();
      await page.goto(adam.page_url);
      await settled(page);
      await checkPage(page, "payer page", language);
      await expect(page.getByRole("img", { name: adam.reference })).toBeVisible();
      await page.goto("/sign-in");
      await expect(page.locator(html)).toHaveAttribute("lang", "en");
    });
  });
}

test("a chosen language stays after a reload and wins over the browser", async ({ owner }) => {
  const { page, api, context } = owner;
  const { adam } = await busyClub(api);
  await context.clearCookies();
  await page.goto("/");
  await page.getByRole("button", { name: "العربية" }).click();
  await expect(page.locator(html)).toHaveAttribute("dir", "rtl");
  await page.reload();
  await expect(page.locator(html)).toHaveAttribute("dir", "rtl");
  await page.goto(adam.page_url);
  await expect(page.locator(html)).toHaveAttribute("lang", "ar");
});

test("a language chosen in the app is kept for the account's emails", async ({ owner }) => {
  const { page, api } = owner;
  await page.goto("/app/new");
  await settled(page);
  const saved = page.waitForResponse((response) => response.request().method() === "PATCH");
  await page.getByRole("button", { name: "العربية" }).click();
  expect((await saved).status()).toBe(200);
  expect(await api.get("/auth/me")).toMatchObject({ language: "ar" });
  await api.send("PATCH", "/auth/me", { language: "en" });
});

test("the theme is there before the first paint, and the choice stays", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/", { waitUntil: "commit" });
  await expect(page.locator(html)).toHaveAttribute("data-theme", "dark");
  await page.getByLabel("Colours").selectOption("light");
  await page.reload();
  await expect(page.locator(html)).toHaveAttribute("data-theme", "light");
  expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe(
    "rgb(238, 242, 247)",
  );
});
