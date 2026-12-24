import { cleanup, screen } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import i18n from "@/i18n";
import { payer, renderInOrganisation } from "@/features/review/testing";
import { DashboardPage } from "./DashboardPage";

const totals = {
  expected: "40.000",
  collected: "40.000",
  outstanding: "0.000",
  overpaid: "0.000",
  paid_on_cancelled: "0.000",
};
const show = (maybe_returned: unknown, permissions?: Parameters<typeof renderInOrganisation>[1]) => {
  const dashboard = {
    totals,
    counts: { unpaid: 0, partial: 0, paid: 2, overpaid: 0, refunded: 0, cancelled: 0 },
    claimed: 0,
    owing_count: 0,
    owing: [],
    maybe_returned,
    collections: [],
    review: { suggested: 0, unmatched: 0 },
    last_import: { status: "done", finished_at: "2026-01-10T09:00:00Z" },
  };
  vi.stubGlobal("fetch", () => Promise.resolve(new Response(JSON.stringify(dashboard))));
  return renderInOrganisation(<DashboardPage />, permissions);
};
const lina = payer("Lina Testwell", "0.000", { reference: "TQ-7K3M9P", paid: "15.000", status: "paid" });

beforeAll(() => i18n.loadNamespaces(["dashboard", "payers", "reports"]));
afterEach(cleanup);

it("names payments that may have been returned and links to each payer", async () => {
  show({ count: 3, items: [lina] });
  expect(await screen.findByText("3 confirmed payments may have been returned")).toBeVisible();
  expect(screen.getByRole("link", { name: /Lina Testwell.*15\.000/ })).toHaveAttribute(
    "href",
    "/app/org/collections/collection?q=TQ-7K3M9P",
  );
  expect(screen.getByText(/^2 more appear here/)).toBeVisible();
  expect(screen.queryByText("Nothing is waiting for you.")).not.toBeInTheDocument();
});

it("shows no warning without such a payment, nor to a viewer, who cannot act on it", async () => {
  show({ count: 0, items: [] });
  expect(await screen.findByText("Nothing is waiting for you.")).toBeVisible();
  cleanup();
  show({ count: 1, items: [lina] }, ["view"]);
  expect(await screen.findByText("Everyone has paid")).toBeVisible();
  expect(screen.queryByText(/may have been returned/)).not.toBeInTheDocument();
});
