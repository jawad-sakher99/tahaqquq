import { keepPreviousData, useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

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

export interface Transaction {
  id: string;
  booked_at: string;
  amount: string;
  remaining: string;
  sender_name: string;
  note: string;
  bank_reference: string | null;
  dismissed_at: string | null;
}

export interface Reason {
  code: string;
  [value: string]: string;
}

export interface Suggestion {
  id: string;
  rule: "M1" | "M2" | "M3" | "M4" | "M5" | "M6" | "M7";
  amount: string;
  score: number;
  reasons: Reason[];
  request: RequestSummary;
}

export interface ReviewItem {
  transaction: Transaction;
  suggestions: Suggestion[];
}

export interface ReviewList {
  items: ReviewItem[];
  next_cursor: string | null;
}

export const REVIEW_STATES = ["suggested", "unmatched", "dismissed"] as const;
export type ReviewState = (typeof REVIEW_STATES)[number];

export interface History {
  allocations: {
    id: string;
    amount: string;
    source: "auto" | "manual";
    created_at: string;
    reversed_at: string | null;
    transaction_id: string;
    booked_at: string;
    bank_reference: string | null;
  }[];
  refunds: { id: string; amount: string; note: string | null; created_at: string }[];
}

export const organisationPath = (organisationId: string) => `/organisations/${organisationId}`;
export const reviewKey = (organisationId: string) => ["organisations", organisationId, "review"];

export function useReviewQueue(organisationId: string, state: ReviewState) {
  return useInfiniteQuery({
    queryKey: [...reviewKey(organisationId), "list", state],
    queryFn: ({ pageParam, signal }) => {
      const cursor = pageParam === null ? "" : `&cursor=${encodeURIComponent(pageParam)}`;
      return api<ReviewList>(`${organisationPath(organisationId)}/review?state=${state}${cursor}`, {
        signal,
      });
    },
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  });
}

export function useReviewCounts(organisationId: string) {
  return useQuery({
    queryKey: [...reviewKey(organisationId), "counts"],
    queryFn: ({ signal }) =>
      api<Record<ReviewState, number>>(`${organisationPath(organisationId)}/review/counts`, { signal }),
  });
}

export function usePayerSearch(organisationId: string, text: string) {
  return useQuery({
    queryKey: [...reviewKey(organisationId), "search", text],
    queryFn: ({ signal }) =>
      api<{ items: RequestSummary[] }>(
        `${organisationPath(organisationId)}/review/search?q=${encodeURIComponent(text)}`,
        { signal },
      ),
    enabled: text.length >= 2,
    placeholderData: keepPreviousData,
  });
}

export function useHistory(organisationId: string, requestId: string) {
  return useQuery({
    queryKey: [...reviewKey(organisationId), "history", requestId],
    queryFn: ({ signal }) =>
      api<History>(`${organisationPath(organisationId)}/payment-requests/${requestId}/history`, { signal }),
  });
}

/** A decision changes payment statuses, totals and other suggestions, so everything of the organisation is refreshed. */
export function useRefreshOrganisation(organisationId: string) {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: ["organisations", organisationId] });
}
