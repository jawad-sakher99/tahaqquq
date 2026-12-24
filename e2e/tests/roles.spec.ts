import { Api, busyClub, expect, mailedLink, newEmail, PASSWORD, settled, test } from "../support.ts";

// A member who types the address of a page that is not theirs gets a refusal, which the browser reports.
test.use({ allowedErrors: /status of 403/ });

for (const role of ["viewer", "treasurer"] as const) {
  test(`a ${role} is invited by email and sees only what the role allows`, async ({ owner, browser }) => {
    test.setTimeout(120_000);
    const { club, lina, adam } = await busyClub(owner.api);
    await owner.api.send("PATCH", club.url(`/payment-requests/${adam.id}`), {
      phone: "0790000123",
    });
    const email = newEmail(role);
    await owner.page.goto(club.path("settings"));
    await owner.page.getByLabel("Email").fill(email);
    await owner.page.getByLabel("Role", { exact: true }).selectOption(role);
    await owner.page.getByRole("button", { name: "Send invitation" }).click();
    await expect(owner.page.getByText(`Invitation sent to ${email}`)).toBeVisible();

    const context = await browser.newContext();
    const page = await context.newPage();
    const api = new Api(context.request);
    await api.signUp(email);
    await page.goto(await mailedLink(email, "invitation"));
    await page.getByRole("main").getByRole("link", { name: "Sign in" }).click();
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.getByRole("button", { name: "Accept invitation" }).click();
    await settled(page);

    const menu = page.getByRole("navigation", { name: "Main" }).getByRole("link");
    const main = page.getByRole("main");
    const actions = () => main.getByRole("button").allTextContents();
    const statusOf = (method: string, url: string, body: object = {}) =>
      api.send(method, club.url(url), body).then(
        () => 200,
        (error: Error) => Number(/: (\d{3}) /.exec(error.message)?.[1]),
      );

    if (role === "treasurer") {
      await expect(menu).toHaveText([
        "Overview",
        "Collections",
        "Statements",
        "Review",
        "Reports",
        "Activity log",
        "Settings",
      ]);
      await page.goto(club.path("settings"));
      await settled(page);
      expect(await actions()).toEqual(["Leave organisation"]);
      expect(
        await statusOf("POST", "/api-keys", {
          name: "x",
          scopes: ["payment_requests:read"],
        }),
      ).toBe(403);
    } else {
      await expect(menu).toHaveText(["Overview", "Collections", "Reports", "Settings"]);
      await page.goto(club.path("dashboard"));
      await settled(page);
      expect(await actions()).toEqual([]);
      await expect(main.getByRole("link", { name: /Review|Find the payer|Import/ })).toHaveCount(0);

      await page.goto(club.path(`collections/${club.collectionId}`));
      await settled(page);
      await expect(main.getByRole("link", { name: "Edit" })).toHaveCount(0);
      await expect(main).not.toContainText("0790000123");
      expect(new Set(await actions())).toEqual(new Set(["Payments"]));
      await page.getByRole("button", { name: `Payments of ${lina.payer_name}` }).click();
      await expect(main.getByText("Money received")).toBeVisible();
      expect(new Set(await actions())).toEqual(new Set(["Payments", "Close"]));

      for (const path of ["review", "audit", "integrations", "collections/new"]) {
        await page.goto(club.path(path));
        await page.waitForLoadState("networkidle");
        const offered = (await actions()).filter((name) => name !== "Try again");
        expect.soft(offered, `${path}, opened by its address`).toEqual([]);
        await expect.soft(main, path).toContainText(/permission|Only an owner/);
      }
      await page.goto(club.path("imports"));
      await settled(page);
      expect(await actions()).toEqual([]);
      await expect(page.locator("input[type=file]")).toHaveCount(0);
      await page.goto(club.path("settings"));
      await settled(page);
      expect(await actions()).toEqual(["Leave organisation"]);
      expect(
        await statusOf("POST", `/payment-requests/${lina.id}/refunds`, {
          amount: "1.000",
        }),
      ).toBe(403);
      expect(await statusOf("POST", `/collections/${club.collectionId}/close`)).toBe(403);
      expect(await statusOf("GET", "/review/counts")).toBe(403);
    }

    // Removed by the owner while the page is open: the next step shows nothing any more.
    await owner.page.reload();
    await owner.page.getByRole("button", { name: `Remove ${email}` }).click();
    await owner.page.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
    await expect(owner.page.getByRole("dialog")).toHaveCount(0);
    await page.goto(club.path("reports"));
    await expect(page.getByRole("heading", { name: "This page does not exist" })).toBeVisible();
    await expect(page.getByText(lina.payer_name)).toHaveCount(0);
    await context.close();
  });
}
