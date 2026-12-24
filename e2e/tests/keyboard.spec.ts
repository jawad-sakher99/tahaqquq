import type { Locator, Page } from "@playwright/test";
import { busyClub, expect, lookAtTransfer, PASSWORD, settled, statement, test } from "../support.ts";

/** Reaches an element with Tab only, and checks that the person can see where the focus is. */
async function tabTo(page: Page, target: Locator, key: "Tab" | "Shift+Tab" = "Tab") {
  await expect(target).toBeVisible();
  for (let step = 0; step < 90; step += 1) {
    if (await target.evaluate((element) => element === document.activeElement)) {
      const visible = await target.evaluate((element) => {
        const { outlineStyle, outlineWidth } = getComputedStyle(element);
        return outlineStyle !== "none" && parseFloat(outlineWidth) > 0;
      });
      expect(visible, `visible focus on ${target}`).toBe(true);
      return;
    }
    await page.keyboard.press(key);
  }
  throw new Error(`Tab does not reach ${target}`);
}

async function press(page: Page, name: string | RegExp, role: "button" | "link" = "button") {
  await tabTo(page, page.getByRole(role, { name, exact: true }));
  await page.keyboard.press("Enter");
}

async function type(page: Page, label: string | RegExp, text: string) {
  await tabTo(page, page.getByLabel(label, { exact: true }));
  await page.keyboard.press("Control+a");
  await page.keyboard.type(text);
}

const focused = (page: Page) => page.evaluate(() => document.activeElement?.tagName ?? "");

test("signing in, a collection, a payer and a statement", async ({ page, ownerEmail }) => {
  test.setTimeout(120_000);
  await page.goto("/sign-in");
  await settled(page);
  await type(page, "Email", ownerEmail);
  await type(page, "Password", PASSWORD);
  await page.keyboard.press("Enter");
  await page.waitForURL(/\/app/);

  await page.goto("/app/new");
  await settled(page);
  await type(page, "Organisation name", "Keyboard club");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Find out who has paid" })).toBeVisible();

  await tabTo(page, page.getByRole("main").getByRole("link", { name: "New collection" }));
  await page.keyboard.press("Enter");
  await type(page, "Title", "Typed only");
  await type(page, "CliQ alias", "NOT-A-REAL-ALIAS");
  await type(page, "Name of the price", "Student");
  await type(page, "Amount (JOD)", "15");
  await press(page, "Create collection");
  await expect(page.getByRole("heading", { name: "Typed only" })).toBeVisible();
  await press(page, "Open collection");
  await expect(page.getByRole("button", { name: "Close collection" })).toBeVisible();

  await press(page, "Add payer");
  await expect(page.getByLabel("Name", { exact: true })).toBeFocused();
  await page.keyboard.type("Lina Testwell");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: /Lina Testwell.* was added/ })).toBeFocused();
  await press(page, "Close");
  await expect(page.getByRole("heading", { name: "Payers" })).toBeFocused();

  await tabTo(page, page.getByRole("link", { name: "Statements" }), "Shift+Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Bank statements" })).toBeVisible();
  const chooser = page.waitForEvent("filechooser");
  await press(page, "Choose a file");
  await (
    await chooser
  ).setFiles({
    name: "a.csv",
    mimeType: "text/csv",
    buffer: statement([{ sender: "Dana", amount: "15.000" }]),
  });
  await expect(page.getByRole("heading", { name: "Tell us what each column holds" })).toBeFocused();
  await press(page, "Check the rows");
  await press(page, "Import 1 row");
  await expect(page.getByText("1 row was imported.")).toBeVisible();
  await press(page, "Go to review", "link");
  await expect(page.getByRole("heading", { name: "Review transfers" })).toBeVisible();
});

test("a review with a split and an undo, a refund, a report and an invitation", async ({ owner }) => {
  test.setTimeout(120_000);
  const { page, api } = owner;
  const { club } = await busyClub(api);
  const main = page.getByRole("main");

  await page.goto(club.path("review?state=unmatched"));
  await settled(page);
  await lookAtTransfer(page);
  await page.keyboard.press("s");
  for (const name of ["Adam", "Noor"]) {
    await page.keyboard.press("/");
    await expect(page.getByLabel("Find another payer")).toBeFocused();
    await page.keyboard.type(name);
    const found = page.getByRole("button", { name: new RegExp(`^${name}`) });
    await tabTo(page, found);
    await page.keyboard.press("Enter");
    await expect(main.getByRole("checkbox", { name: new RegExp(name) })).toBeFocused();
  }
  await type(page, /Amount for .*Adam/, "5");
  await type(page, /Amount for .*Noor/, "2.5");
  await press(page, /^Confirm 7\.500 for 2 payers/);
  await expect(main.getByText(/^Confirmed: 7\.500/)).toBeVisible();
  await expect(
    page.getByRole("heading", {
      name: "Every transfer has a match or a suggestion",
    }),
  ).toBeFocused();
  await page.waitForLoadState("networkidle");
  await page.keyboard.press("u");
  await expect(main.getByText(/^Undone: 7\.500/)).toBeVisible();
  await expect(page.locator("#review-transfer")).toBeFocused();

  // The list of shortcuts opens and closes, and the focus comes back.
  await page.keyboard.press("Shift+Slash");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator("#review-transfer")).toBeFocused();

  await page.goto(club.path(`collections/${club.collectionId}`));
  await settled(page);
  await press(page, "Manage Lina Testwell");
  await press(page, "Record a refund");
  await expect(page.getByLabel("Amount you sent back")).toBeFocused();
  await page.keyboard.type("5");
  await page.keyboard.press("Enter");
  await expect(main.getByRole("heading", { name: "Refunds" })).toBeFocused();
  await press(page, "Cancel payment request");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(main.getByRole("button", { name: "Cancel payment request" })).toBeFocused();

  await page.goto(club.path("reports"));
  await settled(page);
  const download = page.waitForEvent("download");
  await press(page, "Download as Excel");
  await download;

  await page.goto(club.path("settings"));
  await settled(page);
  await type(page, "Email", "keyboard-invitation@example.com");
  await tabTo(page, page.getByLabel("Role", { exact: true }));
  await page.keyboard.press("t");
  await expect(page.getByLabel("Role", { exact: true })).toHaveValue("treasurer");
  await press(page, "Send invitation");
  await expect(page.getByText(/Invitation sent to/)).toBeVisible();
  expect(await focused(page)).toBe("BUTTON");
});

test("the skip link, the payer page and the menu on a phone", async ({ owner: { page, api } }) => {
  const { club, adam } = await busyClub(api);
  await page.goto(club.path("dashboard"));
  await settled(page);
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();

  await page.setViewportSize({ width: 360, height: 740 });
  await page.reload();
  await settled(page);
  await press(page, "Menu");
  await press(page, "Reports", "link");
  await expect(page.getByRole("heading", { name: "Reports" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Settings" })).toBeHidden();
  await expect(page.getByRole("main")).toBeFocused();

  await page.goto(adam.page_url);
  await settled(page);
  await press(page, "I have paid");
  await expect(page.getByText("Not confirmed yet")).toBeVisible();
  await expect.poll(() => focused(page)).toBe("DIV");
});
