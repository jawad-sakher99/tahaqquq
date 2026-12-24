/** What the review tests share: synthetic transfers and a small stand-in for the API. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import "@/i18n";
import { OrganisationProvider } from "@/lib/organisation";
import type { RequestSummary } from "@/lib/payments";
import type { Permission } from "@/lib/permissions";
import type { ReviewItem, Suggestion, Transaction } from "./api";

export const payer = (
  name: string,
  remaining = "15.000",
  more: Partial<RequestSummary> = {},
): RequestSummary => ({
  id: `request-${name}`,
  reference: "TQ-7K3M9P",
  payer_name: name,
  collection_id: "collection",
  collection_title: "Sample workshop",
  amount_due: remaining,
  paid: "0.000",
  remaining,
  status: "unpaid",
  claimed_at: null,
  ...more,
});

export const suggest = (
  rule: Suggestion["rule"],
  request: RequestSummary,
  amount = request.remaining,
  codes: string[] = ["code_exact"],
): Suggestion => ({
  id: `suggestion-${request.id}`,
  rule,
  amount,
  score: 90,
  reasons: codes.map((code) => ({ code, written: "TQ-7K4M9P", total: "40.000" })),
  request,
});

export const transfer = (
  id: string,
  amount: string,
  suggestions: Suggestion[],
  more: Partial<Transaction> = {},
): ReviewItem => ({
  transaction: {
    id,
    booked_at: "2026-01-10T09:00:00Z",
    amount,
    remaining: amount,
    sender_name: `Sender ${id}`,
    note: "Workshop TQ-7K3M9P",
    bank_reference: null,
    dismissed_at: null,
    may_repeat: false,
    ...more,
  },
  suggestions,
});

export interface Sent {
  path: string;
  body: unknown;
}

/** `answer` may replace the answer to a request. Everything sent with POST is recorded in `sent`. */
export function fakeApi(
  data: { suggested: ReviewItem[]; found?: RequestSummary[]; history?: unknown },
  answer?: (path: string) => Response | Promise<Response> | undefined,
) {
  const sent: Sent[] = [];
  const json = (body: unknown) => new Response(JSON.stringify(body));
  const fetch = vi.fn(async (url: string, init: RequestInit) => {
    const path = url.replace("/api/organisations/org/", "");
    if (init.method === "POST") {
      sent.push({ path, body: init.body ? (JSON.parse(init.body as string) as unknown) : undefined });
    }
    const special = await answer?.(path);
    if (special) return special;
    if (path.startsWith("review?")) {
      const items = path.includes("state=suggested") ? data.suggested : [];
      return json({ items, next_cursor: null });
    }
    if (path === "review/counts")
      return json({ suggested: data.suggested.length, unmatched: 0, dismissed: 0 });
    if (path.startsWith("review/search")) return json({ items: data.found ?? [] });
    if (path.endsWith("/history")) return json(data.history);
    const decided = /^review\/([^/]+)\/(confirm|reject|dismiss)$/.exec(path);
    if (decided) {
      const { request_ids: rejected } = (sent.at(-1)?.body ?? {}) as { request_ids?: string[] };
      data.suggested = data.suggested.flatMap((item) => {
        if (item.transaction.id !== decided[1]) return [item];
        const suggestions = item.suggestions.filter(
          ({ request }) => rejected && !rejected.includes(request.id),
        );
        return suggestions.length > 0 ? [{ ...item, suggestions }] : [];
      });
    }
    if (decided?.[2] === "confirm") {
      const { allocations } = sent.at(-1)?.body as { allocations: unknown[] };
      return json({ allocation_ids: allocations.map((_, index) => `allocation-${index + 1}`) });
    }
    return new Response(null, { status: 204 });
  });
  vi.stubGlobal("fetch", fetch);
  return { sent, fetch, data };
}

export const refusal = (status: number, code: string) =>
  new Response(JSON.stringify({ error: { code, message: code, details: null, request_id: "req-1" } }), {
    status,
  });

export function renderInOrganisation(
  page: ReactNode,
  permissions: Permission[] = ["view", "review", "import_statements"],
) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const organisation = {
    id: "org",
    name: "Sample club",
    auto_confirm: true,
    role: "owner" as const,
    permissions,
  };
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <OrganisationProvider organisation={organisation}>
          <Suspense>{page}</Suspense>
        </OrganisationProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...view, client };
}
