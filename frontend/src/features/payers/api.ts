import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import type { PaymentStatus } from "@/components/StatusBadge";
import { api, ApiError } from "@/lib/api";
import { useOrganisation } from "@/lib/organisation";

/** A payment request as every list shows it. */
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

export interface Payer extends RequestSummary {
  /** Masked by the API for members who may not see contact details. */
  phone: string | null;
  email: string | null;
}

/** The link can be read only once, right after it was made. */
export interface CreatedPayer extends Payer {
  page_url: string;
}

export type ImportedPayer = Pick<CreatedPayer, "id" | "payer_name" | "reference" | "amount_due" | "page_url">;

export interface PriceOption {
  id: string;
  label: string;
  amount: string;
}

interface CollectionInfo {
  status: "draft" | "open" | "closed";
  personal_data_deleted_at: string | null;
  price_options: PriceOption[];
}

export const STATUS_FILTERS = [
  "unpaid",
  "claimed",
  "partial",
  "paid",
  "overpaid",
  "refunded",
  "cancelled",
] as const;
export type StatusFilter = (typeof STATUS_FILTERS)[number];

export function useCollectionInfo(collectionId: string) {
  const { id } = useOrganisation();
  return useQuery({
    queryKey: ["organisations", id, "collections", "info", collectionId],
    queryFn: ({ signal }) =>
      api<CollectionInfo>(`/organisations/${id}/collections/${collectionId}`, { signal }),
  });
}

export function usePayers(collectionId: string, status: StatusFilter | "", search: string) {
  const { id } = useOrganisation();
  return useInfiniteQuery({
    queryKey: ["organisations", id, "payers", collectionId, status, search],
    queryFn: ({ pageParam, signal }) => {
      const query = new URLSearchParams();
      if (status) query.set("status", status);
      if (search) query.set("q", search);
      if (pageParam) query.set("cursor", pageParam);
      return api<{ items: Payer[]; next_cursor: string | null }>(
        `/organisations/${id}/collections/${collectionId}/payment-requests?${query}`,
        { signal },
      );
    },
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    placeholderData: keepPreviousData,
  });
}

/** Totals, reports and the review queue show the same payers, so everything of the organisation is refreshed. */
function useChange<Input, Output>(path: string, method: "POST" | "PATCH" = "POST") {
  const { id } = useOrganisation();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Input) => api<Output>(`/organisations/${id}${path}`, { method, body }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["organisations", id] });
    },
  });
}

export interface NewPayer {
  payer_name: string;
  phone: string | null;
  email: string | null;
  amount_due: string | null;
  price_option_id: string | null;
}

export function useAddPayer(collectionId: string) {
  return useChange<NewPayer, CreatedPayer>(`/collections/${collectionId}/payment-requests`);
}

export function useImportPayers(collectionId: string) {
  return useChange<FormData, { items: ImportedPayer[]; ignored_columns: string[] }>(
    `/collections/${collectionId}/payment-requests/import`,
  );
}

export type PayerChanges = Partial<Pick<Payer, "payer_name" | "phone" | "email" | "amount_due">>;

export function useEditPayer(requestId: string) {
  return useChange<PayerChanges, Payer>(`/payment-requests/${requestId}`, "PATCH");
}

export function useCancelPayer(requestId: string) {
  return useChange<undefined, Payer>(`/payment-requests/${requestId}/cancel`);
}

export function useReplaceLink(requestId: string) {
  return useChange<undefined, { page_url: string }>(`/payment-requests/${requestId}/new-link`);
}

/** The names of the fields that the API refused. */
export function refusedFields(error: unknown): string[] {
  if (!(error instanceof ApiError) || error.code !== "invalid_input") return [];
  return (error.details as { field: (string | number)[] }[]).map((detail) => String(detail.field[1]));
}
