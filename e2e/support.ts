import { randomUUID } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { AxeBuilder } from "@axe-core/playwright";
import {
  expect,
  request,
  test as base,
  type APIRequestContext,
  type BrowserContext,
  type Page,
} from "@playwright/test";

export const PASSWORD = "four quiet synthetic words";
const MAILPIT = process.env.E2E_MAILPIT ?? "http://127.0.0.1:28025";
const LOCALES = path.resolve(import.meta.dirname, "../frontend/src");

export type Language = "en" | "ar";
type Words = { [key: string]: string | Words };

const readWords = (file: string) => JSON.parse(readFileSync(file, "utf8")) as Words;

/** The app's own sentence, for tests that run in both languages: `words("ar", "review:undo")`. */
export function words(language: Language, name: string): string {
  const [namespace = "", key = ""] = name.split(":");
  const folder = namespace === "common" ? "i18n" : `features/${namespace}`;
  let value: string | Words | undefined = readWords(
    path.join(LOCALES, folder, "locales", `${language}.json`),
  );
  for (const part of key.split(".")) value = typeof value === "object" ? value[part] : undefined;
  if (typeof value !== "string") throw new Error(`No word ${name}`);
  return value;
}

/** Every key of every feature, to find one that is shown instead of its words. */
const allKeys = new Set<string>();
for (const file of readdirSync(LOCALES, {
  recursive: true,
  encoding: "utf8",
})) {
  if (!/locales.en\.json$/.test(file)) continue;
  const collect = (tree: Words, prefix: string) => {
    for (const [key, value] of Object.entries(tree)) {
      if (typeof value === "object") collect(value, `${prefix}${key}.`);
      else if (prefix || /[a-z][A-Z]/.test(key)) allKeys.add((prefix + key).replace(/_(one|other)$/, ""));
    }
  };
  collect(readWords(path.join(LOCALES, file)), "");
}

if (!allKeys.has("statement.outgoing")) throw new Error("The app's words were not found");

export const newEmail = (name = "person") => `${name}-${randomUUID().slice(0, 8)}@example.com`;

/** The newest link that was mailed to this address. Mailpit is shared, so only this address is ever asked for. */
export async function mailedLink(email: string, page: string): Promise<string> {
  let link: string | undefined;
  await expect(async () => {
    const found = await fetch(`${MAILPIT}/api/v1/search?query=${encodeURIComponent(`to:"${email}"`)}`);
    const { messages } = (await found.json()) as { messages: { ID: string }[] };
    for (const { ID } of messages) {
      const message = (await (await fetch(`${MAILPIT}/api/v1/message/${ID}`)).json()) as { Text: string };
      link = new RegExp(`https?://\\S+/${page}#\\S+`).exec(message.Text)?.[0];
      if (link) return;
    }
    throw new Error(`No ${page} mail for this address`);
  }).toPass({ timeout: 15_000 });
  return link ?? "";
}

const newAddress = () => `10.${[0, 0, 0].map(() => Math.floor(Math.random() * 254) + 1).join(".")}`;

/** The API as the web app uses it: cookies of the browser, and the CSRF header. */
export class Api {
  constructor(
    private readonly context: APIRequestContext,
    private readonly address = newAddress(),
  ) {}

  async send<T = unknown>(
    method: string,
    url: string,
    body?: object,
    form?: Record<string, unknown>,
  ): Promise<T> {
    const { cookies } = await this.context.storageState();
    const csrf = cookies.find(({ name }) => name === "tq_csrf")?.value;
    const response = await this.context.fetch(`/api${url}`, {
      method,
      headers: {
        "X-Forwarded-For": this.address,
        ...(csrf && { "X-CSRF-Token": decodeURIComponent(csrf) }),
      },
      ...(body && { data: body }),
      ...(form && {
        multipart: form as {
          [name: string]: { name: string; mimeType: string; buffer: Buffer };
        },
      }),
    });
    if (!response.ok()) throw new Error(`${method} ${url}: ${response.status()} ${await response.text()}`);
    return (response.status() === 204 ? undefined : await response.json()) as T;
  }

  get = <T>(url: string) => this.send<T>("GET", url);
  post = <T>(url: string, body: object = {}) => this.send<T>("POST", url, body);

  async signUp(email: string) {
    await this.post("/auth/sign-up", {
      email,
      password: PASSWORD,
      language: "en",
    });
    const link = await mailedLink(email, "verify-email");
    await this.post("/auth/verify-email", {
      token: link.split("#")[1],
      password: PASSWORD,
    });
  }

  signIn = (email: string) => this.post("/auth/sign-in", { email, password: PASSWORD });
}

export interface Payer {
  id: string;
  payer_name: string;
  reference: string;
  amount_due: string;
  page_url: string;
}

export interface Row {
  date?: string;
  note?: string;
  sender?: string;
  amount: string;
}

export const daysAgo = (days: number) =>
  new Date(Date.now() - days * 86_400_000).toLocaleDateString("sv-SE", {
    timeZone: "Asia/Amman",
  });

export const statement = (rows: Row[]) =>
  Buffer.from(
    [
      "Date,Description,Sender,Amount,Reference",
      ...rows.map(({ date = daysAgo(1), note = "", sender = "", amount }) =>
        [date, note, sender, amount, `E2E-${randomUUID().slice(0, 13)}`].join(","),
      ),
    ].join("\n"),
  );

const csv = (buffer: Buffer) => ({
  file: { name: "file.csv", mimeType: "text/csv", buffer },
});

/** An organisation with an open collection, filled through the API. */
export class Club {
  private constructor(
    readonly api: Api,
    readonly id: string,
    readonly collectionId: string,
  ) {}

  readonly path = (page: string) => `/app/${this.id}/${page}`;
  readonly url = (rest: string) => `/organisations/${this.id}${rest}`;

  static async create(api: Api, options: { name?: string; autoConfirm?: boolean } = {}) {
    const { name = "Sample robotics club", autoConfirm = true } = options;
    const { id } = await api.post<{ id: string }>("/organisations", { name });
    if (!autoConfirm) await api.send("PATCH", `/organisations/${id}`, { auto_confirm: false });
    const collection = await api.post<{ id: string }>(`/organisations/${id}/collections`, {
      title: "Workshop fees",
      cliq_alias: "NOT-A-REAL-ALIAS",
      opens_at: null,
      closes_at: null,
      price_options: [{ id: null, label: "Student", amount: "15.000" }],
    });
    await api.post(`/organisations/${id}/collections/${collection.id}/open`);
    return new Club(api, id, collection.id);
  }

  async payers(list: [name: string, amount: string][]) {
    const buffer = Buffer.from(["name,amount", ...list.map((payer) => payer.join(","))].join("\n"));
    const url = this.url(`/collections/${this.collectionId}/payment-requests/import`);
    const { items } = await this.api.send<{ items: Payer[] }>("POST", url, undefined, csv(buffer));
    return list.map(([name]) => {
      const payer = items.find(({ payer_name }) => payer_name === name);
      if (!payer) throw new Error(`No payer ${name}`);
      return payer;
    });
  }

  /** Imports the rows and waits until every one of them was confirmed or is in the review queue. */
  async transfers(rows: Row[], expected: { suggested?: number; unmatched?: number }) {
    const upload = await this.api.send<{
      import: { id: string };
      suggested_mapping: object;
    }>("POST", this.url("/imports"), undefined, csv(statement(rows)));
    await this.api.post(this.url(`/imports/${upload.import.id}/start`), {
      mapping: upload.suggested_mapping,
      save_layout_as: null,
    });
    await expect
      .poll(
        async () => (await this.api.get<{ status: string }>(this.url(`/imports/${upload.import.id}`))).status,
        {
          timeout: 30_000,
        },
      )
      .toBe("done");
    await expect
      .poll(() => this.api.get(this.url("/review/counts")), { timeout: 30_000 })
      .toMatchObject({ suggested: 0, unmatched: 0, ...expected });
  }

  async totals() {
    const { totals } = await this.api.get<{ totals: Record<string, string> }>(this.url("/dashboard"));
    return totals;
  }

  async history(payer: Payer) {
    return this.api.get<{
      allocations: { amount: string; reversed_at: string | null }[];
      refunds: { amount: string }[];
    }>(this.url(`/payment-requests/${payer.id}/history`));
  }
}

/** Two confirmed payments, a suggestion of every kind, a claim, a dismissed transfer and a refund. */
export async function busyClub(api: Api, name = "Sample robotics club") {
  const club = await Club.create(api, { name });
  const [lina, salma, adam, karim, maya, rami, tala, noor] = await club.payers([
    ["Lina Testwell", "15.000"],
    ["سلمى تجريبي", "15.000"],
    ["Adam Sampleton", "25.000"],
    ["كريم نموذجي", "25.000"],
    ["Maya Placeholder", "15.000"],
    ["Rami Placeholder", "15.000"],
    ["Tala Mockford", "25.000"],
    ["Noor Fakeworth", "1250.500"],
  ]);
  if (!lina || !salma || !adam || !karim || !maya || !rami || !tala || !noor)
    throw new Error("payers missing");
  await club.transfers(
    [
      {
        date: daysAgo(7),
        note: `Workshop ${lina.reference}`,
        sender: "LINA TESTWELL",
        amount: "15.000",
      },
      {
        date: daysAgo(6),
        note: `رسوم الورشة ${salma.reference}`,
        sender: "سلمى تجريبي",
        amount: "15.000",
      },
      {
        date: daysAgo(5),
        note: "Workshop fee",
        sender: "ADAM SAMPLETON",
        amount: "25.000",
      },
      {
        date: daysAgo(4),
        note: `رسوم الورشة ${karim.reference}`,
        sender: "كريم نموذجي",
        amount: "20.000",
      },
      {
        date: daysAgo(3),
        note: `${maya.reference} ${rami.reference}`,
        sender: "MAYA PLACEHOLDER",
        amount: "30.000",
      },
      {
        date: daysAgo(2),
        note: "Second-hand textbook",
        sender: "Dana Imaginary",
        amount: "7.500",
      },
      {
        date: daysAgo(2),
        note: "Printing",
        sender: "Sample Print Shop",
        amount: "-12.000",
      },
    ],
    { suggested: 3, unmatched: 1 },
  );
  await api.post(`/public/payments/${tala.page_url.split("/").at(-1)}/claim`);
  return { club, lina, salma, adam, karim, maya, rami, tala, noor };
}

interface Person {
  context: BrowserContext;
  page: Page;
  api: Api;
  email: string;
}

interface Fixtures {
  /** Messages the browser may write for this test, such as a request that the test makes fail on purpose. */
  allowedErrors: RegExp;
  watchErrors: undefined;
  ownerEmail: string;
  /** The owner's browser, signed in. */
  owner: Person;
}

export const test = base.extend<Fixtures>({
  allowedErrors: [/(?!)/, { option: true }],
  watchErrors: [
    async ({ context, allowedErrors }, use) => {
      const errors: string[] = [];
      context.on("console", (message) => {
        if (message.type() === "error") errors.push(`${message.text()} ${message.location().url}`);
      });
      context.on("weberror", (error) => errors.push(String(error.error())));
      await use(undefined);
      expect(errors.filter((error) => !allowedErrors.test(error))).toEqual([]);
    },
    { auto: true },
  ],
  // A new account for every test, because the app limits what one person may do in an hour.
  ownerEmail: async ({}, use) => {
    const email = newEmail("owner");
    const http = await request.newContext({
      baseURL: "http://localhost:28110",
    });
    await new Api(http).signUp(email);
    await http.dispose();
    await use(email);
  },
  owner: async ({ context, page, ownerEmail }, use) => {
    const api = new Api(context.request);
    await api.signIn(ownerEmail);
    await use({ context, page, api, email: ownerEmail });
  },
});

export { expect };

/** Waits until the page has its content and no request is under way. */
export async function settled(page: Page) {
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await expect(page.getByRole("main")).not.toHaveAttribute("aria-busy", "true");
}

/** A transfer that has just appeared takes no decision for 350 ms, so that a double click cannot decide unseen. */
export const lookAtTransfer = (page: Page) => page.waitForTimeout(400);

/**
 * What must hold on every page: the direction, words instead of key names, no sideways scrolling, and no serious
 * finding of axe. Checks go on after a failure, so one run lists every broken page.
 */
export async function checkPage(page: Page, name: string, language: Language) {
  const check = expect.configure({ soft: true });
  await check(page.locator("html"), name).toHaveAttribute("dir", language === "ar" ? "rtl" : "ltr");
  await check(page.locator("html"), name).toHaveAttribute("lang", language);
  const { texts, wide } = await page.evaluate(() => {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const texts: string[] = [];
    while (walker.nextNode()) texts.push(walker.currentNode.textContent?.trim() ?? "");
    for (const element of document.querySelectorAll("[aria-label], [title], [placeholder]"))
      for (const attribute of ["aria-label", "title", "placeholder"])
        texts.push(element.getAttribute(attribute) ?? "");
    const { scrollWidth, clientWidth } = document.documentElement;
    return { texts, wide: scrollWidth - clientWidth };
  });
  const keys = texts.filter((text) => allKeys.has(text) || text.includes("{{"));
  check(keys, `${name}: key names instead of words`).toEqual([]);
  check(wide, `${name}: pixels wider than the screen`).toBeLessThanOrEqual(0);
  // Stamps and buttons fade in, and axe would measure the colour half way.
  await page.evaluate(() => Promise.all(document.getAnimations().map((animation) => animation.finished)));
  const { violations } = await new AxeBuilder({ page }).analyze();
  const serious = violations
    .filter(({ impact }) => impact === "serious" || impact === "critical")
    .map(
      ({ id, nodes }) =>
        `${id}: ${nodes
          .map(({ target }) => target.join(" "))
          .slice(0, 3)
          .join(" | ")}`,
    );
  check(serious, `${name}: serious findings of axe`).toEqual([]);
}

/** Before the page opens, as if the person had chosen it on an earlier visit. */
export const remember = (target: BrowserContext, values: { language?: Language; theme?: "light" | "dark" }) =>
  target.addInitScript((saved) => {
    if (location.protocol !== "http:") return; // axe opens a blank page, which has no storage.
    for (const [name, value] of Object.entries(saved))
      if (!localStorage.getItem(name)) localStorage.setItem(name, value);
  }, values);
