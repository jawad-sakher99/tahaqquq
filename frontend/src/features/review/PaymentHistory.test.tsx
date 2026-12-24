import { act, cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import i18n from "@/i18n";
import { PaymentHistory } from "./PaymentHistory";
import { fakeApi, refusal, renderInOrganisation } from "./testing";

const allocation = (id: string, amount: string, reversed_at: string | null = null) => ({
  id,
  amount,
  source: "manual",
  created_at: "2026-01-10T09:00:00Z",
  reversed_at,
  transaction_id: `transfer-${id}`,
  booked_at: "2026-01-09T09:00:00Z",
  bank_reference: null,
});
// 15.000 came in and stays, 25.000 was undone, 5.000 was sent back: 10.000 is left.
const history = {
  allocations: [allocation("a", "15.000"), allocation("b", "25.000", "2026-01-11T09:00:00Z")],
  refunds: [{ id: "r", amount: "5.000", note: null, created_at: "2026-01-12T09:00:00Z" }],
};

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const type = (label: RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

async function open(permissions?: Parameters<typeof renderInOrganisation>[1]) {
  const api = fakeApi({ suggested: [], history }, (path) => {
    if (path.endsWith("/refunds")) return new Response("{}", { status: 201 });
    if (!path.endsWith("/reverse")) return undefined;
    return new Promise((done) => setTimeout(() => done(new Response(null, { status: 204 })), 200));
  });
  renderInOrganisation(<PaymentHistory requestId="request" />, permissions);
  await wait(50);
  return api;
}

beforeEach(async () => {
  await i18n.loadNamespaces("review");
  vi.useFakeTimers();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

it("counts neither undone money nor refunds as money that can be sent back", async () => {
  const { sent } = await open();
  click("Record a refund");
  expect(screen.getByText("At most 10.000")).toBeVisible();
  type(/^Amount/, "10.001");
  click("Record refund");
  expect(screen.getByText(/more than the 10\.000/)).toBeVisible();
  type(/^Amount/, "١٠");
  click("Record refund");
  await wait(50);
  expect(sent).toEqual([
    {
      path: "payment-requests/request/refunds",
      body: { id: expect.any(String) as string, amount: "10.000", note: "" },
    },
  ]);
});

it("records one refund for a double click, also when the phone is too busy to redraw in between", async () => {
  const { sent } = await open();
  click("Record a refund");
  type(/^Amount/, "3");
  const submit = screen.getByRole("button", { name: "Record refund" });
  act(() => {
    submit.click();
    submit.click();
  });
  await wait(50);
  expect(sent).toHaveLength(1);
});

it("undoes a confirmation once for a double click", async () => {
  const { sent } = await open();
  click("Undo 15.000");
  await wait(1); // The browser redraws between two real clicks, and the answer takes 200 ms.
  click("Undo 15.000");
  await wait(150);
  expect(sent).toEqual([{ path: "allocations/a/reverse", body: undefined }]);
  expect(screen.queryByRole("button", { name: "Undo 25.000" })).not.toBeInTheDocument();
});

it("shows a viewer the money, and no button that changes it", async () => {
  await open(["view"]);
  expect(screen.getByText("15.000")).toBeVisible();
  expect(screen.queryAllByRole("button")).toEqual([]);
});

it("sends the same refund again after a lost answer, and a new one from a newly opened form", async () => {
  let lost = true;
  const { sent } = fakeApi({ suggested: [], history }, (path) => {
    if (!path.endsWith("/refunds")) return undefined;
    if (lost) throw new TypeError("connection lost");
    return new Response("{}", { status: 201 });
  });
  renderInOrganisation(<PaymentHistory requestId="request" />);
  await wait(50);
  const fill = async () => {
    click("Record a refund");
    type(/^Amount/, "3");
    click("Record refund");
    await wait(50);
  };
  await fill();
  expect(screen.getByText(/Could not reach the server/)).toBeVisible();
  lost = false;
  click("Record refund");
  await wait(50);
  await fill();
  const ids = sent.map(({ body }) => (body as { id: string }).id);
  expect(ids).toHaveLength(3);
  expect(ids[1]).toBe(ids[0]);
  expect(ids[2]).not.toBe(ids[0]);
});

it("asks for an empty note when the collection's personal data was deleted, and then records the refund", async () => {
  const { sent } = fakeApi({ suggested: [], history }, (path) => {
    if (!path.endsWith("/refunds")) return undefined;
    const { note } = sent.at(-1)?.body as { note: string };
    return note ? refusal(409, "personal_data_deleted") : new Response("{}", { status: 201 });
  });
  renderInOrganisation(<PaymentHistory requestId="request" />);
  await wait(50);
  click("Record a refund");
  type(/^Amount/, "3");
  type(/^Note/, "for Lina");
  click("Record refund");
  await wait(50);
  expect(screen.getByRole("alert")).toHaveTextContent(/Empty the note, then record the refund again/);
  type(/^Note/, "");
  click("Record refund");
  await wait(50);
  expect(sent.at(-1)?.body).toMatchObject({ amount: "3.000", note: "" });
  expect(screen.getByRole("button", { name: "Record a refund" })).toBeVisible();
});
