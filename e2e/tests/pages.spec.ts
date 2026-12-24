import { randomUUID } from "node:crypto";
import type { Page } from "@playwright/test";
import {
  busyClub,
  checkPage,
  expect,
  remember,
  settled,
  statement,
  test,
  words,
  type Language,
} from "../support.ts";

const PHONE = { width: 360, height: 740 };
const DESKTOP = { width: 1280, height: 800 };

async function checkBothSizes(page: Page, name: string, language: Language) {
  for (const [size, viewport] of Object.entries({
    phone: PHONE,
    desktop: DESKTOP,
  })) {
    await page.setViewportSize(viewport);
    await checkPage(page, `${name} (${size})`, language);
  }
}

for (const language of ["en", "ar"] as const) {
  for (const theme of ["light", "dark"] as const) {
    test.describe(`${language}, ${theme}`, () => {
      test.describe.configure({ timeout: 300_000 });
      test.beforeEach(({ context }) => remember(context, { language, theme }));

      test("every page of an organisation", async ({ owner }) => {
        const { page, api } = owner;
        const { club, lina } = await busyClub(api);
        const { items } = await api.get<{
          items: { transaction: { id: string } }[];
        }>(club.url("/review?state=unmatched"));
        await api.post(club.url(`/payment-requests/${lina.id}/refunds`), {
          id: randomUUID(),
          amount: "5.000",
          note: "sample",
        });
        await api.post(club.url("/api-keys"), {
          name: "Sample shop",
          scopes: ["payment_requests:read"],
        });
        const pages = [
          "dashboard",
          "collections",
          "collections?status=draft",
          "collections/new",
          `collections/${club.collectionId}`,
          `collections/${club.collectionId}/edit`,
          "imports",
          "review",
          "review?state=unmatched",
          "reports",
          "reports?view=statement",
          "reports?view=statement&from=2001-01-01&to=2001-01-02",
          "audit",
          "integrations",
          "settings",
          "does-not-exist",
        ];
        for (const path of pages) {
          await page.goto(club.path(path));
          await settled(page);
          await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
          await checkBothSizes(page, path.replace(club.collectionId, "one"), language);
        }
        await api.post(club.url(`/review/${items[0]?.transaction.id}/dismiss`));
        for (const path of ["review?state=dismissed", "../new"]) {
          await page.goto(club.path(path));
          await settled(page);
          await checkBothSizes(page, path, language);
        }
      });

      test("what opens inside the pages", async ({ owner }) => {
        const { page, api } = owner;
        const { club, lina } = await busyClub(api);
        const press = (name: string) =>
          page.getByRole("button", { name: words(language, name), exact: true }).click();

        await page.goto(club.path(`collections/${club.collectionId}`));
        await press("payers:add.title");
        await checkBothSizes(page, "add a payer", language);
        await press("common:close");
        await press("payers:import.title");
        await checkBothSizes(page, "import payers", language);
        await press("common:close");
        await page
          .getByRole("button", {
            name: words(language, "payers:manageName").replace("{{name}}", lina.payer_name),
          })
          .click();
        await expect(page.getByText(words(language, "review:history.received"))).toBeVisible();
        await press("review:refund.open");
        await checkBothSizes(page, "a payer with its refund form", language);
        await press("payers:cancel.submit");
        await expect(page.getByRole("dialog")).toBeVisible();
        await checkBothSizes(page, "a dialog", language);

        await page.goto(club.path("imports"));
        await page.locator("input[type=file]").setInputFiles({
          name: "statement.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(
            "Date,Description,Sender,Amount\n03/04/2026,رسوم الورشة,سلمى تجريبي,15.000\n04/04/2026,no amount,X,\n",
          ),
        });
        await expect(page.getByText(words(language, "imports:map.title"))).toBeVisible();
        await checkBothSizes(page, "the columns of a statement", language);
        await page
          .getByRole("radio", {
            name: new RegExp(words(language, "imports:dateFormats.DMY")),
          })
          .check();
        await press("imports:map.check");
        await expect(
          page.getByRole("heading", {
            name: words(language, "imports:preview.badTitle"),
          }),
        ).toBeVisible();
        await checkBothSizes(page, "the preview of a statement", language);

        await page.goto(club.path("review"));
        await settled(page);
        await press("review:shortcuts.title");
        await checkBothSizes(page, "the shortcuts", language);
        await page.keyboard.press("Escape");
        await press("review:split");
        await checkBothSizes(page, "a split", language);

        await page.goto(club.path("integrations"));
        await page.getByLabel(words(language, "integrations:keys.name")).fill("Sample shop");
        await press("integrations:keys.create");
        await expect(page.getByText(words(language, "integrations:secret.once"))).toBeVisible();
        await checkBothSizes(page, "a new key", language);

        await page.setViewportSize(PHONE);
        await press("organisations:shell.menu");
        await checkPage(page, "the menu on a phone", language);
      });

      test.describe("without an account", () => {
        // The browser itself reports the 404 of the link that is not valid.
        test.use({ allowedErrors: /status of 404.*\/api\/public\/payments\// });

        test("every public page", async ({ owner }) => {
          const { page, context, api } = owner;
          const { lina, tala, adam } = await busyClub(api);
          await context.clearCookies();
          const paths = {
            home: "/",
            "sign in": "/sign-in",
            "sign up": "/sign-up",
            "forgotten password": "/forgot-password",
            "new password": "/reset-password#token",
            "confirm email": "/verify-email#token",
            "confirm email without a token": "/verify-email",
            invitation: "/invitation#token",
            "unknown page": "/nothing/here",
            "payer, unpaid": new URL(adam.page_url).pathname,
            "payer, says paid": new URL(tala.page_url).pathname,
            "payer, paid": new URL(lina.page_url).pathname,
            "payer, wrong link": "/p/wrong-link",
          };
          for (const [name, path] of Object.entries(paths)) {
            await page.goto(path);
            await settled(page);
            await checkBothSizes(page, name, language);
          }
        });
      });
    });
  }
}

test("a statement with only bad rows still fits a phone", async ({ owner }) => {
  const { page, api } = owner;
  const { club } = await busyClub(api);
  await page.setViewportSize(PHONE);
  await page.goto(club.path("imports"));
  const buffer = statement(
    Array.from({ length: 120 }, () => ({
      date: "never",
      note: "x".repeat(120),
      amount: "?",
    })),
  );
  await page.locator("input[type=file]").setInputFiles({ name: "a.csv", mimeType: "text/csv", buffer });
  await page.getByRole("radio", { name: /Year, month, day/ }).check();
  await page.getByRole("button", { name: "Check the rows" }).click();
  await expect(page.getByText("And 20 more rows.")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Import/ })).toHaveCount(0);
  await checkPage(page, "only bad rows", "en");
});
