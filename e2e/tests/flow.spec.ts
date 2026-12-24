import { readFile } from "node:fs/promises";
import { expect, lookAtTransfer, mailedLink, newEmail, PASSWORD, statement, test } from "../support.ts";

test("from sign-up to the Excel report", async ({ page, context }) => {
  test.setTimeout(180_000);
  const email = newEmail("flow");
  const heading = (name: string | RegExp) => page.getByRole("heading", { name });
  const press = (name: string | RegExp) => page.getByRole("button", { name }).click();
  const codes: Record<string, string> = {};
  let lina = "";

  await test.step("sign up and confirm the address", async () => {
    await page.goto("/sign-up");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Choose a password").fill(PASSWORD);
    await press("Create account");
    await expect(heading("Check your email")).toBeVisible();
    await page.goto(await mailedLink(email, "verify-email"));
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await press("Confirm email");
    await expect(heading("Email confirmed")).toBeVisible();
    await page.getByRole("main").getByRole("link", { name: "Sign in" }).click();
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await press("Sign in");
  });

  await test.step("create an organisation and a collection", async () => {
    await page.getByLabel("Organisation name").fill("Sample chess club");
    await press("Create organisation");
    await expect(heading("Find out who has paid")).toBeVisible();
    await page.getByRole("main").getByRole("link", { name: "New collection" }).click();
    await page.getByLabel("Title").fill("Spring tournament");
    await page.getByLabel("CliQ alias").fill("NOT-A-REAL-ALIAS");
    await page.getByLabel("Name of the price").fill("Student");
    await page.getByLabel("Amount (JOD)").fill("١٥");
    await press("Create collection");
    await expect(heading("Spring tournament")).toBeVisible();
    await press("Open collection");
    await expect(page.getByRole("button", { name: "Close collection" })).toBeVisible();
  });

  await test.step("add the payers from a CSV file, which gives back their links", async () => {
    await press("Import from CSV");
    const list =
      "\uFEFFname,price option,amount\nLina Testwell,Student,\nسلمى تجريبي,,25.000\nAdam Sampleton,,25.000\n" +
      "Omar Placeholder,Student,\nBasel Mockford,,12.500\n";
    await page.getByLabel("CSV file").setInputFiles({
      name: "payers.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(list),
    });
    const download = page.waitForEvent("download");
    await press("Import payers");
    await expect(page.getByText("5 payers were added")).toBeVisible();
    const file = await readFile(await (await download).path(), "utf8");
    for (const line of file.split("\r\n").slice(1, 6)) {
      const [name = "", code = "", , link = ""] = line.slice(1, -1).split('","');
      codes[name] = code;
      if (name === "Lina Testwell") lina = link;
    }
    expect(Object.keys(codes)).toHaveLength(5);
  });

  await test.step("a payer sees the slip and says they paid, which does not make it paid", async () => {
    const payer = await context.newPage();
    await payer.goto(lina);
    await expect(payer.getByRole("img", { name: codes["Lina Testwell"] ?? "?" })).toBeVisible();
    await expect(payer.getByText("15.000").first()).toBeVisible();
    await payer.getByRole("button", { name: "I have paid" }).click();
    await expect(payer.getByText("Not confirmed yet")).toBeVisible();
    await payer.close();
    await expect(page.getByRole("listitem").filter({ hasText: "Lina Testwell" })).toContainText(
      "Says they paid",
    );
    await expect(page.getByText("0.000 JOD").first()).toBeVisible();
  });

  await test.step("import the bank statement", async () => {
    await page.getByRole("link", { name: "Statements" }).click();
    await page.locator("input[type=file]").setInputFiles({
      name: "statement.csv",
      mimeType: "text/csv",
      buffer: statement([
        {
          note: `fees ${codes["Lina Testwell"]}`,
          sender: "LINA TESTWELL",
          amount: "15.000",
        },
        {
          note: `رسوم ${codes["سلمى تجريبي"]}`,
          sender: "سلمى تجريبي",
          amount: "20.000",
        },
        {
          note: "for Adam and Omar",
          sender: "Dana Imaginary",
          amount: "40.000",
        },
        { note: "tournament", sender: "BASEL MOCKFORD", amount: "12.500" },
        { note: "Printing", sender: "Sample Print Shop", amount: "-7.000" },
      ]),
    });
    await expect(heading("Tell us what each column holds")).toBeVisible();
    await press("Check the rows");
    await expect(page.getByRole("cell", { name: "Money out" })).toBeVisible();
    await press("Import 5 rows");
    await expect(page.getByText("5 rows were imported.")).toBeVisible({
      timeout: 20_000,
    });
    await page.getByRole("link", { name: "Go to review" }).click();
  });

  const main = page.getByRole("main");
  const tab = (name: string) =>
    page.getByRole("navigation", { name: "Kinds of transfers" }).getByRole("link", { name });

  await test.step("confirm a different amount, undo it and confirm it again", async () => {
    await expect(tab("Suggested")).toHaveText("Suggested2");
    const list = page.getByRole("navigation", {
      name: "Transfers in this list",
    });
    await list.getByRole("button", { name: /سلمى/ }).click();
    await expect(main.getByText("Only 20.000 arrived and 25.000 is due.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Confirm", exact: true })).toBeDisabled();
    await main.getByRole("radio").check();
    await press(/^Confirm 20\.000/);
    await expect(main.getByText(/^Confirmed: 20\.000/)).toBeVisible();
    await press("Undo");
    await expect(main.getByText(/^Undone: 20\.000/)).toBeVisible();
    await expect(main.getByRole("heading", { level: 2, name: /20\.000/ })).toBeVisible();
    await main.getByRole("radio").check();
    await press(/^Confirm 20\.000/);
    await expect(main.getByText(/^Confirmed: 20\.000/)).toBeVisible();
  });

  await test.step("reject a guess, which then is not suggested again", async () => {
    await expect(main.getByText(/sender’s name is similar to .*Basel/)).toBeVisible();
    await lookAtTransfer(page);
    await press("Reject Basel Mockford");
    await expect(main.getByText(/^Rejected for 12\.500/)).toBeVisible();
    await expect(tab("Suggested")).toHaveText("Suggested0");
    await expect(tab("No match")).toHaveText("No match2");
  });

  await test.step("split one transfer between two people", async () => {
    await tab("No match").click();
    await page.getByRole("button", { name: /Dana Imaginary/ }).click();
    await press("Split between payers");
    for (const name of ["Adam", "Omar"]) {
      await page.getByLabel("Find another payer").fill(name);
      await page.getByRole("button", { name: new RegExp(`${name}.*TQ-`) }).click();
    }
    await expect(page.getByLabel(/Amount for .*Adam/)).toHaveValue("25.000");
    await expect(page.getByLabel(/Amount for .*Omar/)).toHaveValue("15.000");
    await expect(main.getByText("Left to allocate: 0.000")).toBeVisible();
    await press("Confirm 40.000 for 2 payers");
    await expect(main.getByText(/^Confirmed: 40\.000/)).toBeVisible();
  });

  await test.step("the reports explain every dinar", async () => {
    await page.getByRole("link", { name: "Reports" }).click();
    const totals = page.getByRole("region", { name: "Totals" });
    await expect(totals).toContainText("Collected75.000");
    await expect(totals).toContainText("Still owed17.500");
    await expect(heading("2 payers still owe")).toBeVisible();
    const download = page.waitForEvent("download");
    await press("Download as Excel");
    const file = await download;
    expect(file.suggestedFilename()).toBe("Spring tournament.xlsx");
    expect((await readFile(await file.path())).subarray(0, 2).toString()).toBe("PK");
    await page.getByRole("link", { name: "Reconciliation" }).click();
    await expect(page.getByRole("row", { name: /Money in/ })).toContainText("87.500");
    await expect(page.getByRole("row", { name: /Difference\. Every dinar is explained/ })).toContainText(
      "0.000",
    );
  });

  await test.step("the payer's page follows the bank statement", async () => {
    await page.goto(lina);
    await expect(page.getByText("Paid in full")).toBeVisible();
    await expect(page.getByRole("button", { name: "I have paid" })).toHaveCount(0);
  });
});
