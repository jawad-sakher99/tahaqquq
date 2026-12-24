import { Club, expect, test, type Row } from "../support.ts";

test("a review session with 200 transfers, by keyboard only", async ({ owner }) => {
  test.setTimeout(420_000);
  const { page, api } = owner;
  const club = await Club.create(api, {
    name: "Large sample club",
    autoConfirm: false,
  });
  const names = Array.from({ length: 200 }, (_, index) => `Payer ${String(index + 1).padStart(3, "0")}`);
  const payers = await club.payers(names.map((name) => [name, "15.000"]));
  // Every tenth sends too little and every tenth forgets the code. The others are exact.
  const kind = (index: number) => (index % 10 === 3 ? "less" : index % 10 === 7 ? "nobody" : "exact");
  const rows = payers.map(({ reference }, index): Row => {
    if (kind(index) === "nobody") return { note: "books", sender: `Stranger ${index}`, amount: "3.250" };
    return {
      note: `fees ${reference}`,
      sender: "X",
      amount: kind(index) === "less" ? "10.000" : "15.000",
    };
  });
  await club.transfers(rows, { suggested: 180, unmatched: 20 });
  await club.payers([["Late Payer", "3.250"]]);

  await page.goto(club.path("review"));
  const title = page.locator("#review-transfer");
  await expect(title).toHaveText(/^Transfer 1 of 180/);

  const steps: number[] = [];
  let confirmed = 0;
  for (let left = 180; left > 0; left -= 1) {
    const before = await title.textContent();
    await page.waitForTimeout(360);
    // C must do nothing for another amount until the payer is chosen.
    if (before?.includes("10.000")) {
      await page.keyboard.press("c");
      await page.keyboard.press("1");
    }
    const started = performance.now();
    await page.keyboard.press("c");
    confirmed += 1;
    if (left > 1) await expect(title).not.toHaveText(before ?? "", { timeout: 5_000 });
    steps.push(performance.now() - started);
  }
  await expect(page.getByRole("heading", { name: "Nothing waits for you here" })).toBeVisible();
  steps.sort((a, b) => a - b);
  const median = steps[Math.floor(steps.length / 2)] ?? 0;
  const slowest = steps.at(-1) ?? 0;
  console.log(`next transfer after C: median ${median.toFixed(0)} ms, slowest ${slowest.toFixed(0)} ms`);
  expect(median).toBeLessThan(300);

  await page.goto(club.path("review?state=unmatched"));
  await expect(title).toHaveText(/^Transfer 1 of 20/);
  for (let left = 20; left > 0; left -= 1) {
    await page.waitForTimeout(360);
    const before = await title.textContent();
    await page.keyboard.press("d");
    if (left > 1) await expect(title).not.toHaveText(before ?? "");
  }
  await expect(page.getByRole("heading", { name: "Every transfer has a match" })).toBeVisible();

  expect(confirmed).toBe(180);
  await expect
    .poll(() => api.get(club.url("/review/counts")))
    .toEqual({ suggested: 0, unmatched: 0, dismissed: 20 });
  // 160 × 15 + 20 × 10
  expect((await club.totals()).collected).toBe("2600.000");
});
