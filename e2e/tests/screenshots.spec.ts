import path from "node:path";
import type { Page } from "@playwright/test";
import { busyClub, lookAtTransfer, remember, settled, statement, test } from "../support.ts";

const save = (page: Page, name: string) =>
  page.screenshot({
    animations: "disabled",
    path: path.resolve(import.meta.dirname, "../../docs/images", `${name}.png`),
  });

test.describe("in English", () => {
  test.use({ viewport: { width: 1280, height: 860 } });

  test("overview, review, import, reports and the dark theme", async ({ owner: { page, api } }) => {
    const { club, adam } = await busyClub(api, "Sample robotics club");
    await page.goto(club.path("dashboard"));
    await settled(page);
    await save(page, "overview");

    await page.goto(club.path("review"));
    await page.getByRole("navigation", { name: "Transfers in this list" }).getByText("ADAM").click();
    await page.getByRole("radio", { name: new RegExp(adam.payer_name) }).check();
    await lookAtTransfer(page);
    await save(page, "review");
    await page.getByLabel("Colours").selectOption("dark");
    await save(page, "review-dark");
    await page.getByLabel("Colours").selectOption("light");

    await page.goto(club.path("reports?view=statement"));
    await settled(page);
    await save(page, "reconciliation");

    await page.goto(club.path("imports"));
    await page.locator("input[type=file]").setInputFiles({
      name: "statement.csv",
      mimeType: "text/csv",
      buffer: statement([
        {
          note: `Workshop ${adam.reference}`,
          sender: "ADAM SAMPLETON",
          amount: "25.000",
        },
        { note: "رسوم الورشة", sender: "كريم نموذجي", amount: "5.000" },
        { note: "Printing", sender: "Sample Print Shop", amount: "-12.000" },
      ]),
    });
    await page.getByRole("button", { name: "Check the rows" }).click();
    await page.getByRole("button", { name: "Import 3 rows" }).waitFor();
    await save(page, "import-preview");
  });
});

test("in Arabic, on a computer and on a phone", async ({ owner: { page, context, api } }) => {
  await remember(context, { language: "ar" });
  const { club, adam } = await busyClub(api, "نادي الروبوتات التجريبي");
  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto(club.path("review"));
  await settled(page);
  await lookAtTransfer(page);
  await save(page, "review-arabic");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(club.path("dashboard"));
  await settled(page);
  await save(page, "overview-arabic-phone");
  await page.goto(adam.page_url);
  await settled(page);
  await save(page, "payer-arabic-phone");
});
