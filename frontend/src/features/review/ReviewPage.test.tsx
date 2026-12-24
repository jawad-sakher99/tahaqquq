import { act, cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import i18n from "@/i18n";
import type { ReviewItem } from "./api";
import { ReviewPage } from "./ReviewPage";
import { fakeApi, payer, refusal, renderInOrganisation, suggest, transfer } from "./testing";

const lina = payer("Lina");
const adam = payer("Adam", "25.000", { reference: "TQ-8M4P2R" });
const next = transfer("next", "15.000", [suggest("M1", payer("Next"))]);

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
/** `code` is the place of the key on the keyboard. */
const press = (code: string, more: KeyboardEventInit = {}, target: Element = document.body) =>
  fireEvent.keyDown(target, { code, ...more });
const button = (name: RegExp | string) => screen.getByRole("button", { name });

async function open(suggested: ReviewItem[], answer?: Parameters<typeof fakeApi>[1], found = [adam]) {
  const api = fakeApi({ suggested, found }, answer);
  const view = renderInOrganisation(<ReviewPage />);
  await wait(50);
  await wait(350);
  return { ...api, ...view };
}

beforeEach(async () => {
  localStorage.clear();
  await i18n.loadNamespaces(["review", "payers"]);
  vi.useFakeTimers();
  Element.prototype.scrollIntoView = vi.fn();
  // jsdom draws nothing, so a dialog is only open or closed here.
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute("open");
  };
});

afterEach(async () => {
  cleanup();
  vi.useRealTimers();
  await i18n.changeLanguage("en");
});

describe("C confirms", () => {
  it("an exact code with the exact amount", async () => {
    const { sent } = await open([transfer("a", "15.000", [suggest("M1", lina)]), next]);
    press("KeyC");
    await wait(0);
    expect(sent).toEqual([
      { path: "review/a/confirm", body: { allocations: [{ request_id: lina.id, amount: "15.000" }] } },
    ]);
  });

  it("a complete split", async () => {
    const { sent } = await open([transfer("a", "40.000", [suggest("M3", lina), suggest("M3", adam)])]);
    press("KeyC");
    await wait(0);
    expect(sent[0]?.body).toEqual({
      allocations: [
        { request_id: lina.id, amount: "15.000" },
        { request_id: adam.id, amount: "25.000" },
      ],
    });
  });

  it("with the same key on an Arabic keyboard", async () => {
    const { sent } = await open([transfer("a", "15.000", [suggest("M1", lina)])]);
    press("KeyC", { key: "ؤ" });
    await wait(0);
    expect(sent).toHaveLength(1);
  });
});

const paid = { ...lina, paid: "15.000", remaining: "0.000", status: "paid" as const };

describe.each<[string, ReviewItem]>([
  ["M2, another amount", transfer("a", "10.000", [suggest("M2", lina, "10.000")])],
  ["M4, a typo in the code", transfer("a", "15.000", [suggest("M4", lina)])],
  ["M5, only name and amount", transfer("a", "15.000", [suggest("M5", lina)])],
  ["M6, several candidates", transfer("a", "15.000", [suggest("M6", lina), suggest("M6", payer("Tala"))])],
  ["M7, a possible duplicate", transfer("a", "15.000", [suggest("M7", paid, "15.000")])],
  [
    "M1 with a shared code",
    transfer("a", "15.000", [suggest("M1", lina, "15.000", ["code_exact", "code_shared"])]),
  ],
  ["M1 for someone who paid meanwhile", transfer("a", "15.000", [suggest("M1", paid, "15.000")])],
  ["M1 for less than the transfer", transfer("a", "20.000", [suggest("M1", lina)])],
  [
    "M1 when part of the due was paid meanwhile",
    transfer("a", "15.000", [suggest("M1", { ...lina, remaining: "5.000" }, "15.000")]),
  ],
  [
    "M1 beside a second suggestion",
    transfer("a", "15.000", [suggest("M1", lina), suggest("M5", payer("Tala"))]),
  ],
  ["M3 that does not add up", transfer("a", "41.000", [suggest("M3", lina), suggest("M3", adam)])],
  ["M3 with one payer left", transfer("a", "40.000", [suggest("M3", lina)])],
  [
    "M3 with a shared code",
    transfer("a", "40.000", [suggest("M3", lina), suggest("M3", adam, "25.000", ["code_shared"])]),
  ],
  [
    "M3 with a cancelled request",
    transfer("a", "40.000", [suggest("M3", lina), suggest("M3", { ...adam, status: "cancelled" })]),
  ],
  [
    "a transfer that was partly used",
    transfer("a", "30.000", [suggest("M1", lina)], { remaining: "10.000" }),
  ],
])("%s", (_name, item) => {
  it("is never confirmed before a person chooses", async () => {
    const { sent } = await open([item, next]);
    expect(button(/^Confirm/)).toBeDisabled();
    press("KeyC");
    fireEvent.click(button(/^Confirm/));
    await wait(1000);
    expect(sent).toEqual([]);
  });
});

it("confirms a guess after the person chose the payer", async () => {
  const { sent } = await open([transfer("a", "15.000", [suggest("M6", lina), suggest("M6", payer("Tala"))])]);
  press("Digit2");
  press("KeyC");
  await wait(0);
  expect(sent[0]?.body).toEqual({ allocations: [{ request_id: "request-Tala", amount: "15.000" }] });
});

it("warns about a duplicate before it can be confirmed", async () => {
  await open([transfer("a", "15.000", [suggest("M7", paid, "15.000")])]);
  press("Digit1");
  expect(screen.getByText(/possible duplicate payment/)).toBeVisible();
});

describe("a key press can never decide about a transfer nobody has seen", () => {
  it("does nothing in the first 350 ms after a transfer appears", async () => {
    const { sent } = await open([
      transfer("a", "15.000", [suggest("M1", lina)]),
      transfer("b", "15.000", [suggest("M1", payer("Basel"))]),
      next,
    ]);
    fireEvent.click(button(/^Confirm/));
    fireEvent.click(button(/^Confirm/));
    press("KeyC");
    press("KeyD");
    press("KeyX");
    await wait(349);
    press("KeyC");
    expect(sent.map(({ path }) => path)).toEqual(["review/a/confirm"]);
    await wait(1);
    press("KeyC");
    await wait(0);
    expect(sent.map(({ path }) => path)).toEqual(["review/a/confirm", "review/b/confirm"]);
  });

  it("ignores a key that is held down", async () => {
    const { sent } = await open([transfer("a", "15.000", [suggest("M1", lina)]), next]);
    press("KeyC", { repeat: true });
    press("KeyX", { repeat: true });
    press("KeyD", { repeat: true });
    await wait(500);
    expect(sent).toEqual([]);
  });

  it("waits again when a refresh changed the suggestion", async () => {
    const { sent, data, client } = await open([transfer("a", "15.000", [suggest("M1", lina)])]);
    data.suggested = [transfer("a", "15.000", [suggest("M1", payer("Someone else"))])];
    await act(() => client.invalidateQueries());
    await wait(500);
    expect(screen.getByText("Someone else")).toBeVisible();
    press("KeyC");
    await wait(0);
    expect(sent).toEqual([]);
  });
});

describe("shortcuts stay quiet", () => {
  const items = () => [transfer("a", "15.000", [suggest("M1", lina)]), next];
  const keys = ["KeyC", "KeyR", "KeyX", "KeyD"];

  it("while a dialog is open", async () => {
    const { sent } = await open(items());
    press("Slash", { shiftKey: true });
    expect(screen.getByRole("dialog")).toBeVisible();
    for (const key of keys) press(key);
    await wait(500);
    expect(sent).toEqual([]);
  });

  it("while the person types in a field", async () => {
    const { sent } = await open(items());
    press("Slash");
    const search = screen.getByRole("searchbox");
    expect(search).toHaveFocus();
    for (const key of keys) press(key, {}, search);
    await wait(500);
    expect(sent).toEqual([]);
  });

  it("with Ctrl, Alt or Cmd, so copying never confirms", async () => {
    const { sent } = await open(items());
    for (const key of keys) for (const name of ["ctrlKey", "altKey", "metaKey"]) press(key, { [name]: true });
    await wait(500);
    expect(sent).toEqual([]);
  });

  it("after they are switched off, also on the next visit", async () => {
    const first = await open(items());
    fireEvent.click(button("Keyboard shortcuts"));
    fireEvent.click(screen.getByRole("checkbox", { name: "Use keyboard shortcuts" }));
    fireEvent.click(button("Close"));
    press("KeyC");
    first.unmount();
    const { sent } = await open(items());
    press("KeyC");
    await wait(500);
    expect([...first.sent, ...sent]).toEqual([]);
  });
});

describe("a split", () => {
  const amountOf = (name: string) => screen.getByLabelText(new RegExp(`Amount for .*${name}`));
  const type = (name: string, value: string) => fireEvent.change(amountOf(name), { target: { value } });
  const add = async () => {
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "Adam" } });
    await wait(250);
    await wait(50);
    fireEvent.click(button(/Adam/));
  };

  it("offers what is left to each payer and sends exact amounts", async () => {
    const { sent } = await open([transfer("a", "30.000", [suggest("M2", lina, "30.000")])]);
    press("KeyS");
    press("Digit1");
    expect(amountOf("Lina")).toHaveValue("15.000");
    await add();
    expect(amountOf("Adam")).toHaveValue("15.000");
    type("Lina", "٠٫١");
    type("Adam", "0.2");
    expect(screen.getByText(/^Left to allocate: 29\.700/)).toBeVisible();
    press("KeyC");
    await wait(0);
    expect(sent[0]?.body).toEqual({
      allocations: [
        { request_id: lina.id, amount: "0.100" },
        { request_id: adam.id, amount: "0.200" },
      ],
    });
  });

  it("cannot give away more than arrived, not even 0.001", async () => {
    const { sent } = await open([transfer("a", "40.000", [suggest("M3", lina), suggest("M3", adam)])]);
    type("Adam", "25.001");
    expect(screen.getByText(/The amounts are 0\.001 more than what arrived/)).toBeVisible();
    expect(button(/^Confirm/)).toBeDisabled();
    press("KeyC");
    type("Adam", "25.000");
    expect(screen.getByText("Left to allocate: 0.000")).toBeVisible();
    await wait(0);
    expect(sent).toEqual([]);
  });

  it.each(["", "0", "0.000", "1,5", "1.0001", "-1", "abc"])(
    "does not accept %j as an amount",
    async (value) => {
      const { sent } = await open([transfer("a", "40.000", [suggest("M3", lina), suggest("M3", adam)])]);
      type("Lina", value);
      expect(button(/^Confirm/)).toBeDisabled();
      press("KeyC");
      await wait(0);
      expect(sent).toEqual([]);
    },
  );

  it("is undone completely, even when someone else already undid one part", async () => {
    const { sent } = await open(
      [transfer("a", "40.000", [suggest("M3", lina), suggest("M3", adam)]), next],
      (path) => (path === "allocations/allocation-1/reverse" ? refusal(409, "already_reversed") : undefined),
    );
    press("KeyC");
    await wait(400);
    press("KeyU");
    await wait(1); // Two real key presses never come in one task.
    press("KeyU");
    await wait(400);
    expect(sent.slice(1).map(({ path }) => path)).toEqual([
      "allocations/allocation-1/reverse",
      "allocations/allocation-2/reverse",
    ]);
    expect(screen.getByText(/^Undone: 40\.000/)).toBeVisible();
  });

  it("continues with the rest when undoing one part failed", async () => {
    let broken = true;
    const { sent } = await open(
      [transfer("a", "40.000", [suggest("M3", lina), suggest("M3", adam)]), next],
      (path) => (broken && path.includes("allocation-2") ? refusal(500, "internal_error") : undefined),
    );
    press("KeyC");
    await wait(400);
    press("KeyU");
    await wait(400);
    broken = false;
    press("KeyU");
    await wait(400);
    expect(sent.slice(1).map(({ path }) => path.split("/")[1])).toEqual([
      "allocation-1",
      "allocation-2",
      "allocation-2",
    ]);
  });
});

it("brings a refused transfer back and names it", async () => {
  await open([transfer("a", "15.000", [suggest("M1", lina)]), next], (path) =>
    path === "review/a/confirm" ? refusal(409, "already_allocated") : undefined,
  );
  press("KeyC");
  await wait(500);
  expect(screen.getByText(/Not done for 15\.000 from .*Sender a.* already confirmed/)).toBeVisible();
  expect(screen.getByRole("navigation", { name: "Transfers in this list" })).toHaveTextContent("Sender a");
  expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
});

it("rejects one suggestion and keeps the transfer open for the others", async () => {
  const { sent } = await open([transfer("a", "15.000", [suggest("M6", lina), suggest("M6", payer("Tala"))])]);
  fireEvent.click(button("Reject Lina"));
  await wait(0);
  expect(sent).toEqual([{ path: "review/a/reject", body: { request_ids: [lina.id] } }]);
  expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Sender a");
});

it("asks the API for nothing when the member may not review", async () => {
  const { fetch } = fakeApi({ suggested: [next] });
  renderInOrganisation(<ReviewPage />, ["view"]);
  await wait(500);
  expect(screen.getByText(/Only an owner or a treasurer/)).toBeVisible();
  expect(fetch).not.toHaveBeenCalled();
});

it.each(["en", "ar"])("shows words and never a key name in %s", async (language) => {
  const missing = vi.fn();
  i18n.options.saveMissing = true;
  i18n.on("missingKey", missing);
  await i18n.changeLanguage(language);
  const everyReason = [
    ...[
      "code_exact",
      "amount_exact",
      "amount_less",
      "amount_more",
      "code_typo",
      "split_total",
      "name_similar",
    ],
    ...["dates_inside", "request_cancelled", "request_closed", "request_paid", "several_candidates"],
    ...["code_shared", "auto_confirm_off", "a_future_reason"],
  ];
  const { container } = await open([
    transfer("a", "15.000", [suggest("M6", lina, "15.000", everyReason), suggest("M6", payer("Tala"))]),
    ...(["M1", "M2", "M3", "M4", "M5", "M7"] as const).map((rule) =>
      transfer(rule, "15.000", [suggest(rule, payer(rule))]),
    ),
  ]);
  press("Digit1");
  press("Slash", { shiftKey: true });
  await wait(0);
  expect(missing).not.toHaveBeenCalled();
  expect(container.textContent).not.toContain("{{");
  if (language === "ar") {
    expect(
      container.textContent.replace(/Lina|Tala|Sender|Sample|Workshop|TQ-\w+|M\d|[JKCRXDSU]\b/gi, ""),
    ).not.toMatch(/[A-Za-z]{3}/);
  }
});

it("confirms once for two taps before the page redraws, and still offers to undo it once", async () => {
  let confirmed = false;
  const { sent } = await open([transfer("a", "15.000", [suggest("M1", lina)]), next], (path) => {
    if (path !== "review/a/confirm" || !confirmed) {
      confirmed ||= path === "review/a/confirm";
      return undefined;
    }
    return refusal(409, "already_allocated");
  });
  const twice = (name: RegExp) => {
    const target = button(name);
    act(() => {
      target.click();
      target.click();
    });
  };
  twice(/^Confirm 15/);
  await wait(50);
  expect(screen.getByText(/^Confirmed: 15\.000/)).toBeVisible();
  twice(/^Undo$/);
  await wait(50);
  expect(sent.map(({ path }) => path)).toEqual(["review/a/confirm", "allocations/allocation-1/reverse"]);
});

it("warns that a transfer may have been imported before, and changes nothing about what C confirms", async () => {
  const { sent } = await open([transfer("a", "15.000", [suggest("M1", lina)], { may_repeat: true }), next]);
  expect(screen.getByText("You may have imported this transfer before")).toBeVisible();
  press("KeyC");
  await wait(0);
  expect(sent).toHaveLength(1);
  await wait(50);
  expect(screen.queryByText("You may have imported this transfer before")).not.toBeInTheDocument();
});

it("says why a collection without personal data takes no more transfers", async () => {
  await open([transfer("a", "15.000", [suggest("M1", lina)]), next], (path) =>
    path === "review/a/confirm" ? refusal(409, "personal_data_deleted") : undefined,
  );
  press("KeyC");
  await wait(50);
  expect(screen.getByText(/^Not done for 15\.000.*it takes no more transfers\.$/)).toBeVisible();
});
