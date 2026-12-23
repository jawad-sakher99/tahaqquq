import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useOrganisation } from "@/lib/organisation";

export type PaymentStatus = "unpaid" | "partial" | "paid" | "overpaid" | "refunded" | "cancelled";

export interface RequestSummary {
  id: string;
  reference: string;
  payer_name: string;
  collection_id: string;
  collection_title: string;
  amount_due: string;
  paid: string;
  remaining: string;
  status: PaymentStatus;
  claimed_at: string | null;
}

/** expected = collected + outstanding - overpaid */
export interface Totals {
  expected: string;
  collected: string;
  outstanding: string;
  overpaid: string;
  refunded: string;
  paid_on_cancelled: string;
}

type CollectionStatus = "draft" | "open" | "closed";

export interface Dashboard {
  totals: Totals;
  counts: Record<PaymentStatus, number>;
  claimed: number;
  owing_count: number;
  owing: RequestSummary[];
  collections: (Totals & { id: string; title: string; status: CollectionStatus })[];
  review: { suggested: number; unmatched: number };
  last_import: {
    id: string;
    status: "queued" | "running" | "done" | "failed";
    imported_rows: number;
    bad_rows: number;
    created_at: string;
    finished_at: string | null;
  } | null;
}

export interface CollectionReport {
  id: string;
  title: string;
  cliq_alias: string;
  status: CollectionStatus;
  totals: Totals;
  owing_count: number;
  items: RequestSummary[];
}

export interface Part {
  count: number;
  amount: string;
}

export interface Reconciliation {
  incoming: Part;
  allocated: (Part & { collection_id: string; title: string; on_cancelled: string })[];
  partly_allocated: Part;
  in_review: Part;
  unmatched: Part;
  dismissed: Part;
  explained: string;
  difference: string;
  outgoing: Part;
}

/** Only to decide what to show. Amounts are never calculated here. */
export const isPositive = (amount: string) => Number(amount) > 0;

export function useDashboard() {
  const { id } = useOrganisation();
  return useQuery({
    queryKey: ["organisations", id, "dashboard"],
    queryFn: ({ signal }) => api<Dashboard>(`/organisations/${id}/dashboard`, { signal }),
  });
}

export function useCollectionReport(collectionId: string) {
  const { id } = useOrganisation();
  return useQuery({
    queryKey: ["organisations", id, "reports", "collection", collectionId],
    queryFn: ({ signal }) =>
      api<CollectionReport>(`/organisations/${id}/reports/collections/${encodeURIComponent(collectionId)}`, {
        signal,
      }),
  });
}

/** `period` is a query string with `from` and `to`, or empty for every imported statement. */
export function useReconciliation(period: string) {
  const { id } = useOrganisation();
  return useQuery({
    queryKey: ["organisations", id, "reports", "reconciliation", period],
    queryFn: ({ signal }) =>
      api<Reconciliation>(`/organisations/${id}/reports/reconciliation?${period}`, { signal }),
  });
}
