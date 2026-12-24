import type { Locator, Page } from "@playwright/test";
import {
  busyClub,
  expect,
  lookAtTransfer,
  newEmail,
  PASSWORD,
  settled,
  statement,
  test,
} from "../support.ts";

/** Double-clicks and then compares what was sent: one request, however slow the server is. */
async function twice(page: Page, button: Locator, path: RegExp) {
  const sent: string[] = [];
  const record = (request: { method(): string; url(): string }) => {
    if (request.method() !== "GET" && path.test(request.url()))
      sent.push(`${request.method()} ${request.url()}`);
  };
  page.on("request", record);
  await button.dblclick();
  await expect.poll(() => sent.length).toBeGreaterThan(0);
  await page.waitForTimeout(700);
  await page.waitForLoadState("networkidle");
  page.off("request", record);
  // Goes on after a failure, so one run lists every button that sends twice.
  expect.soft(sent, `requests to ${path}`).toHaveLength(1);
}

// A refused second request also shows in the console. The number of requests above is the check for it.
test.use({ allowedErrors: /status of 4\d\d/ });

/** Two clicks before the page can redraw, as on a phone that is busy. */
const clickTwiceAtOnce = (button: Locator) =>
  button.evaluate((element: HTMLElement) => {
    element.click();
    element.click();
  });

const button = (page: Page, name: string | RegExp) => page.getByRole("button", { name, exact: true });

test("setting up", async ({ page }) => {
  const main = page.getByRole("main");
  await page.goto("/sign-up");
  await page.getByLabel("Email").fill(newEmail("double"));
  await page.getByLabel("Choose a password").fill(PASSWORD);
  await twice(page, button(page, "Create account"), /sign-up$/);
  await twice(page, main.getByRole("button", { name: "Send the link again" }), /resend-verification$/);
});

test("organisation, collection and payers", async ({ owner: { page, context } }) => {
  test.setTimeout(120_000);
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/app/new");
  await page.getByLabel("Organisation name").fill("Double click club");
  await twice(page, button(page, "Create organisation"), /organisations$/);
  await page.getByRole("main").getByRole("link", { name: "New collection" }).click();
  await page.getByLabel("Title").fill("Twice");
  await page.getByLabel("CliQ alias").fill("NOT-A-REAL-ALIAS");
  await page.getByLabel("Name of the price").fill("Student");
  await page.getByLabel("Amount (JOD)").fill("15");
  await twice(page, button(page, "Create collection"), /collections$/);
  await twice(page, button(page, "Open collection"), /\/(open|close)$/);
  await expect(button(page, "Close collection")).toBeVisible();

  await button(page, "Add payer").click();
  await page.getByLabel("Name", { exact: true }).fill("Lina Testwell");
  await twice(page, button(page, "Add payer"), /payment-requests$/);
  await button(page, "Close").click();
  await expect.soft(page.getByRole("button", { name: /^Manage/ })).toHaveCount(1);

  await button(page, "Import from CSV").click();
  await page.getByLabel("CSV file").setInputFiles({
    name: "payers.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("name,amount\nAdam Sampleton,25\n"),
  });
  await twice(page, button(page, "Import payers"), /import$/);
  await button(page, "Close").click();
  await expect.soft(page.getByRole("button", { name: /^Manage/ })).toHaveCount(2);

  await button(page, "Manage Adam Sampleton").first().click();
  await twice(page, button(page, "Replace private link"), /new-link$/);
  await page.getByLabel("Amount (JOD)").fill("20");
  await twice(page, button(page, "Save changes"), /payment-requests\/[^/]+$/);
  await button(page, "Manage Adam Sampleton").first().click();
  await button(page, "Cancel payment request").click();
  await twice(
    page,
    page.getByRole("dialog").getByRole("button", { name: "Cancel payment request" }),
    /cancel$/,
  );
  await expect(page.getByRole("listitem").filter({ hasText: "Adam Sampleton" }).first()).toContainText(
    "Cancelled",
  );

  await page.getByRole("link", { name: "Edit" }).click();
  await page.getByLabel("Title").fill("Twice again");
  await twice(page, button(page, "Save changes"), /collections\/[^/]+$/);
  await twice(page, button(page, "Close collection"), /\/(open|close)$/);
  await expect(button(page, "Reopen collection")).toBeVisible();
});

test("a statement and the sample data", async ({ owner: { page, api } }) => {
  const { id } = await api.post<{ id: string }>("/organisations", {
    name: "Double sample club",
  });
  await page.goto(`/app/${id}/imports`);
  await page.locator("input[type=file]").setInputFiles({
    name: "a.csv",
    mimeType: "text/csv",
    buffer: statement([{ amount: "15.000" }]),
  });
  await button(page, "Check the rows").click();
  await twice(page, button(page, "Import 1 row"), /start$/);
  await expect(page.getByText("1 row was imported.")).toBeVisible();

  const empty = await api.post<{ id: string }>("/organisations", {
    name: "Empty club",
  });
  await page.goto(`/app/${empty.id}/dashboard`);
  await twice(page, button(page, "Fill with sample data"), /sample-data$/);
  await expect(page.getByRole("heading", { name: /payments are still owed/ })).toBeVisible();
});

test("every decision in the review", async ({ owner: { page, api } }) => {
  test.setTimeout(120_000);
  const { club, adam, karim } = await busyClub(api);
  await page.goto(club.path("review"));
  const list = page.getByRole("navigation", { name: "Transfers in this list" }).getByRole("button");
  const pick = async (name: RegExp) => {
    await list.filter({ hasText: name }).click();
    await lookAtTransfer(page);
  };

  await pick(/ADAM/);
  await page.getByRole("main").getByRole("radio").check();
  await twice(page, button(page, /^Confirm 25\.000/), /(confirm|reject|dismiss)$/);
  expect((await club.history(adam)).allocations).toHaveLength(1);
  await twice(page, button(page, "Undo"), /reverse$/);
  expect((await club.history(adam)).allocations.filter(({ reversed_at }) => !reversed_at)).toHaveLength(0);

  await pick(/كريم/);
  await twice(page, button(page, /^Reject كريم/), /(confirm|reject|dismiss)$/);
  await pick(/MAYA/);
  await twice(page, button(page, "Dismiss transfer"), /(confirm|reject|dismiss)$/);
  await twice(page, button(page, "Undo"), /restore$/);
  expect((await club.history(karim)).allocations).toHaveLength(0);
});

test("a refund, and undoing a confirmation on the payer's row", async ({ owner: { page, api } }) => {
  const { club, lina, salma } = await busyClub(api);
  await page.goto(club.path(`collections/${club.collectionId}`));
  await button(page, "Manage Lina Testwell").click();
  await button(page, "Record a refund").click();
  await page.getByLabel("Amount you sent back").fill("5");
  await twice(page, button(page, "Record refund"), /refunds$/);
  expect((await club.history(lina)).refunds).toHaveLength(1);
  await button(page, "Close Lina Testwell").click();

  await button(page, "Manage سلمى تجريبي").click();
  await twice(page, button(page, "Undo 15.000"), /reverse$/);
  expect((await club.history(salma)).allocations.filter(({ reversed_at }) => !reversed_at)).toHaveLength(0);
});

test.describe("on a phone too busy to redraw between two clicks", () => {
  test("a refund is recorded once", async ({ owner: { page, api } }) => {
    const { club, lina } = await busyClub(api);
    await page.goto(club.path(`collections/${club.collectionId}`));
    await button(page, "Manage Lina Testwell").click();
    await button(page, "Record a refund").click();
    await page.getByLabel("Amount you sent back").fill("5");
    await clickTwiceAtOnce(button(page, "Record refund"));
    await expect(button(page, "Record a refund")).toBeVisible();
    await page.waitForTimeout(500);
    expect((await club.history(lina)).refunds).toHaveLength(1);
  });

  test("a confirmation and its undo happen once, and no other transfer is touched", async ({
    owner: { page, api },
  }) => {
    const { club, adam } = await busyClub(api);
    await page.goto(club.path("review"));
    const row = page.getByRole("navigation", { name: "Transfers in this list" }).getByRole("button");
    await row.filter({ hasText: "ADAM" }).click();
    await page.getByRole("main").getByRole("radio").check();
    await lookAtTransfer(page);
    await clickTwiceAtOnce(button(page, /^Confirm 25\.000/));
    await expect(page.getByText(/^Confirmed: 25\.000/)).toBeVisible();
    expect(await api.get(club.url("/review/counts"))).toEqual({
      suggested: 2,
      unmatched: 1,
      dismissed: 0,
    });
    expect((await club.history(adam)).allocations).toHaveLength(1);
    await page.waitForLoadState("networkidle");
    await clickTwiceAtOnce(button(page, "Undo"));
    await expect(page.getByText(/^Undone: 25\.000/)).toBeVisible();
    expect((await club.totals()).collected).toBe("30.000");
  });
});

test("the payer's “I have paid”", async ({ owner: { page, api } }) => {
  const { adam } = await busyClub(api);
  await page.goto(adam.page_url);
  await twice(page, button(page, "I have paid"), /claim$/);
  await expect(page.getByText("Not confirmed yet")).toBeVisible();
});

test("settings, members and integrations", async ({ owner: { page, api } }) => {
  test.setTimeout(120_000);
  const { id } = await api.post<{ id: string }>("/organisations", {
    name: "Double settings club",
  });
  await page.goto(`/app/${id}/settings`);
  await settled(page);
  await page.getByLabel("Organisation name").fill("Renamed club");
  await twice(page, button(page, "Save changes"), /organisations\/[^/]+$/);
  const invited = newEmail("invited");
  await page.getByLabel("Email").fill(invited);
  await twice(page, button(page, "Send invitation"), /invitations$/);
  await button(page, `Cancel invitation for ${invited}`).click();
  await twice(
    page,
    page.getByRole("dialog").getByRole("button", { name: "Cancel invitation" }),
    /invitations\//,
  );

  await page.goto(`/app/${id}/integrations`);
  await page.getByLabel("Name of the key").fill("Sample shop");
  await twice(page, button(page, "Create key"), /api-keys$/);
  await button(page, "I saved it").click();
  await button(page, "Revoke Sample shop").first().click();
  await twice(page, page.getByRole("dialog").getByRole("button", { name: "Revoke" }), /api-keys\//);
  await page.getByLabel("Address that receives the updates").fill("http://127.0.0.1:28110/nothing");
  await twice(page, button(page, "Add address"), /webhooks$/);
  await button(page, "I saved it").click();
  await twice(page, page.getByRole("button", { name: /^Send a test/ }).first(), /test$/);
  await twice(page, page.getByRole("button", { name: /^Turn off/ }).first(), /webhooks\/[^/]+$/);
  await expect(page.getByRole("button", { name: /^Turn on/ }).first()).toBeVisible();
  await page
    .getByRole("button", { name: /^Delete/ })
    .first()
    .click();
  await twice(page, page.getByRole("dialog").getByRole("button", { name: "Delete" }), /webhooks\/[^/]+$/);
  await expect.soft(page.getByText("No addresses yet.")).toBeVisible();
});

test("a double click at the speed of a hand does not switch something on and off again", async ({
  owner,
}) => {
  const { page, api } = owner;
  const clickTwice = async (target: Locator) => {
    const box = await target.boundingBox();
    await target.click();
    await page.waitForTimeout(100);
    // At the same place, where another button may be by now.
    await page.mouse.click((box?.x ?? 0) + (box?.width ?? 0) / 2, (box?.y ?? 0) + (box?.height ?? 0) / 2);
    await page.waitForTimeout(700);
  };
  const { id } = await api.post<{ id: string }>("/organisations", {
    name: "Switch club",
  });
  const draft = await api.post<{ id: string }>(`/organisations/${id}/collections`, {
    title: "Draft",
    cliq_alias: "NOT-A-REAL-ALIAS",
    opens_at: null,
    closes_at: null,
    price_options: [{ id: null, label: "Student", amount: "15.000" }],
  });
  await page.goto(`/app/${id}/collections/${draft.id}`);
  await clickTwice(button(page, "Open collection"));
  expect
    .soft(await api.get(`/organisations/${id}/collections/${draft.id}`))
    .toMatchObject({ status: "open" });

  await page.goto(`/app/${id}/integrations`);
  await page.getByLabel("Address that receives the updates").fill("http://127.0.0.1:28110/nothing");
  await button(page, "Add address").click();
  await button(page, "I saved it").click();
  await clickTwice(page.getByRole("button", { name: /^Turn off/ }));
  await expect(page.getByRole("button", { name: /^Turn on/ })).toBeVisible();
});
