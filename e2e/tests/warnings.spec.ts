import { checkPage, Club, daysAgo, expect, settled, test } from "../support.ts";

test("a payment that left the account again is named on the overview until a person handles it", async ({
  owner: { page, api },
}) => {
  const club = await Club.create(api);
  const [lina, adam] = await club.payers([
    ["Lina Testwell", "15.000"],
    ["Adam Sampleton", "15.000"],
  ]);
  if (!lina || !adam) throw new Error("payers missing");
  const paid = [lina, adam].map(({ reference }) => ({
    date: daysAgo(5),
    note: reference,
    amount: "15.000",
  }));
  await club.transfers(paid, {});
  await club.transfers(
    [
      {
        date: daysAgo(3),
        note: `returned ${lina.reference}`,
        amount: "-15.000",
      },
    ],
    {},
  );

  await page.setViewportSize({ width: 360, height: 740 });
  await page.goto(club.path("dashboard"));
  const warning = page.getByRole("heading", {
    name: "1 confirmed payment may have been returned",
  });
  await expect(warning).toBeVisible();
  await checkPage(page, "overview with a returned payment", "en");
  await page.getByRole("link", { name: /Lina Testwell/ }).click();

  // The link opens the collection at this payer only.
  await expect(page.getByRole("button", { name: /^Manage/ })).toHaveCount(1);
  await page.getByRole("button", { name: "Manage Lina Testwell" }).click();
  await page.getByRole("button", { name: "Undo 15.000" }).click();
  await expect(page.getByText("Undone. The money is back in review.")).toBeVisible();
  await page.goto(club.path("dashboard"));
  await settled(page);
  await expect(page.getByText(/^15\.000 JOD collected/).first()).toBeVisible();
  await expect(warning).toHaveCount(0);
});

test("a transfer from two files with different columns carries a warning in the review", async ({
  owner: { page, api },
}) => {
  const club = await Club.create(api);
  await club.payers([["Lina Testwell", "15.000"]]);
  // Each file gives the row another bank reference, so the app cannot know that it is the same one.
  const row = {
    date: daysAgo(4),
    note: "books",
    sender: "Dana Imaginary",
    amount: "7.500",
  };
  await club.transfers([row, { ...row, note: "chairs", sender: "Omar Placeholder" }], { unmatched: 2 });
  await club.transfers([row], { unmatched: 3 });

  await page.goto(club.path("review?state=unmatched"));
  const list = page.getByRole("navigation", { name: "Transfers in this list" }).getByRole("button");
  const warning = page.getByText("You may have imported this transfer before");
  await list.filter({ hasText: "Dana" }).first().click();
  await expect(warning).toBeVisible();
  await checkPage(page, "a transfer that may repeat", "en");
  await list.filter({ hasText: "Omar" }).click();
  await expect(page.locator("#review-transfer")).toContainText("Omar");
  await expect(warning).toHaveCount(0);
});
