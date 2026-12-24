import { expect, settled, test } from "../support.ts";

test("the sample data button fills an empty organisation, once", async ({ owner: { page, api } }) => {
  const { id } = await api.post<{ id: string }>("/organisations", {
    name: "New club",
  });
  await page.goto(`/app/${id}`);
  await page.getByRole("button", { name: "Fill with sample data" }).click();
  await expect(page.getByRole("button", { name: "Fill with sample data" })).toHaveCount(0);
  await expect(page.getByRole("main")).toBeFocused();
  // The worker matches in the background, and the page follows by itself.
  await expect(page.getByText(/^30\.000 JOD collected of 230\.000 JOD expected/).first()).toBeVisible({
    timeout: 20_000,
  });
  await expect(page.getByText("3 transfers have suggested payers")).toBeVisible();
  await expect(page.getByText("1 transfer matches nobody")).toBeVisible();
  await page.reload();
  await settled(page);
  await expect(page.getByRole("button", { name: "Fill with sample data" })).toHaveCount(0);
});

test("an API key is shown once, works, and stops when it is revoked", async ({ owner, playwright }) => {
  const { page, api } = owner;
  const { id } = await api.post<{ id: string }>("/organisations", {
    name: "Connected club",
  });
  await page.goto(`/app/${id}/integrations`);
  await page.getByLabel("Name of the key").fill("Sample shop");
  await page.getByRole("button", { name: "Create key" }).click();
  const secret = await page.getByLabel("Your new API key").inputValue();
  expect(secret).toMatch(/^tq_/);

  const shop = await playwright.request.newContext({
    baseURL: "http://localhost:28110",
  });
  const unknown = "/api/v1/payment-requests/00000000-0000-4000-8000-000000000000";
  const status = async () =>
    (
      await shop.get(unknown, {
        headers: { Authorization: `Bearer ${secret}` },
      })
    ).status();
  expect(await status()).toBe(404);
  await page.getByRole("button", { name: "I saved it" }).click();
  await page.reload();
  await settled(page);
  expect(await page.content()).not.toContain(secret);
  await page.getByRole("button", { name: "Revoke Sample shop" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Revoke" }).click();
  await expect(page.getByText(/^Revoked on/)).toBeVisible();
  expect(await status()).toBe(401);
  await shop.dispose();
});

test("a webhook address gets a test, and the page shows what happened to it", async ({
  owner: { page, api },
}) => {
  const { id } = await api.post<{ id: string }>("/organisations", {
    name: "Webhook club",
  });
  await page.goto(`/app/${id}/integrations`);
  const address = page.getByLabel("Address that receives the updates");
  // This server answers 405 to a POST on a page, which is not a delivery.
  await address.fill("http://127.0.0.1:28110/receiver");
  await page.getByRole("button", { name: "Add address" }).click();
  await page.getByRole("button", { name: "I saved it" }).click();
  await page.getByRole("button", { name: /^Send a test/ }).click();
  await expect(page.getByText("The address answered with code 405.")).toBeVisible({ timeout: 20_000 });
});
