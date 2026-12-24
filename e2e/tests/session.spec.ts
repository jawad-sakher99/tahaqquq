import { busyClub, expect, lookAtTransfer, PASSWORD, settled, test } from "../support.ts";

// The browser reports the 401 that starts each renewal.
test.use({ allowedErrors: /status of 401|WebSocket connection to .* failed/ });

test("work goes on when the short access token runs out", async ({ owner: { page, context, api } }) => {
  const { club, adam } = await busyClub(api);
  // What the browser does by itself after ten minutes.
  const expire = () => context.clearCookies({ name: "tq_access" });
  const refreshes: string[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/auth/refresh")) refreshes.push(request.url());
  });

  await page.goto(club.path("review"));
  await page
    .getByRole("navigation", { name: "Transfers in this list" })
    .getByRole("button", { name: /ADAM/ })
    .click();
  await page.getByRole("main").getByRole("radio").check();
  await lookAtTransfer(page);
  await expire();
  await page.getByRole("button", { name: /^Confirm 25\.000/ }).click();
  await expect(page.getByText(/^Confirmed: 25\.000/)).toBeVisible();
  expect((await club.history(adam)).allocations).toHaveLength(1);
  expect(refreshes).toHaveLength(1);

  await page.goto(club.path("reports"));
  await settled(page);
  await expire();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download as Excel" }).click();
  await download;

  // A page that asks for several things at once still renews once.
  await expire();
  refreshes.length = 0;
  await page.reload();
  await settled(page);
  expect(refreshes).toHaveLength(1);
});

test("two tabs that wake up together both stay signed in", async ({ owner: { page, context, api } }) => {
  const { club } = await busyClub(api);
  const second = await context.newPage();
  await page.goto(club.path("dashboard"));
  await second.goto(club.path("reports"));
  await settled(second);
  for (let round = 0; round < 3; round += 1) {
    await context.clearCookies({ name: "tq_access" });
    await Promise.all([page.reload(), second.reload()]);
    await settled(page);
    await settled(second);
    await expect(page).toHaveURL(/dashboard/);
    await expect(second).toHaveURL(/reports/);
  }
});

test("an ended session leads to sign-in, and then back to the same page", async ({ owner }) => {
  const { page, context, api, email } = owner;
  const { club, lina } = await busyClub(api);
  await page.goto(club.path("reports?view=statement"));
  await settled(page);
  await context.clearCookies();
  await page.getByRole("link", { name: "Collections" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByText(lina.payer_name)).toHaveCount(0);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Collections" })).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`${club.id}/collections`));
});

test("the page follows what others do, without a reload", async ({ owner: { page, api } }) => {
  const { club, adam } = await busyClub(api);
  await page.goto(club.path("dashboard"));
  await expect(page.getByText(/^30\.000 JOD collected/).first()).toBeVisible();
  const { items } = await api.get<{ items: { transaction: { id: string; sender_name: string } }[] }>(
    club.url("/review?state=suggested"),
  );
  const transfer = items.find(({ transaction }) => transaction.sender_name === "ADAM SAMPLETON")?.transaction;
  await api.post(club.url(`/review/${transfer?.id}/confirm`), {
    allocations: [{ request_id: adam.id, amount: "25.000" }],
  });
  await expect(page.getByText(/^55\.000 JOD collected/).first()).toBeVisible();
});

test("signing out shows nothing to the next person, not even with the back button", async ({ owner }) => {
  const { page, api } = owner;
  const { club, lina } = await busyClub(api);
  await page.goto(club.path("reports"));
  await expect(page.getByText(lina.payer_name)).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByText(lina.payer_name)).toHaveCount(0);
});
