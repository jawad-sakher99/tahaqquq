import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { ApiError, api } from "@/lib/api";

export interface Payment {
  collection_title: string;
  organisation_name: string;
  payer_first_name: string;
  amount_due: string;
  paid: string;
  remaining: string;
  cliq_alias: string;
  reference: string;
  status: "unpaid" | "partial" | "paid" | "overpaid" | "refunded" | "cancelled";
  claimed_at: string | null;
  is_open: boolean;
}

export type PaymentState = Payment["status"] | "claimed" | "closed";

const POLL_MS = 20_000;

/** Nothing is left for the payer to do or wait for. */
export function isFinished(payment: Payment): boolean {
  return payment.status !== "unpaid" && payment.status !== "partial";
}

export function paymentState(payment: Payment): PaymentState {
  if (isFinished(payment)) return payment.status;
  if (payment.status === "unpaid" && payment.claimed_at) return "claimed";
  return payment.is_open ? payment.status : "closed";
}

export function isInvalidLink(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

function paymentPath(token: string) {
  return `/public/payments/${encodeURIComponent(token)}`;
}

export function usePayment(token: string) {
  return useQuery({
    queryKey: ["public-payment", token],
    queryFn: ({ signal }) => api<Payment>(paymentPath(token), { signal }),
    // TanStack Query pauses the interval while the tab is hidden.
    refetchInterval: ({ state }) =>
      isInvalidLink(state.error) || (state.data && isFinished(state.data)) ? false : POLL_MS,
  });
}

export function useClaim(token: string) {
  const queryClient = useQueryClient();
  const queryKey = ["public-payment", token];
  return useMutation({
    mutationFn: () => api<Payment>(`${paymentPath(token)}/claim`, { method: "POST" }),
    // Offline, fail now with a message instead of waiting silently for a connection.
    networkMode: "always",
    // A refresh that started earlier would bring back the page from before the claim.
    onMutate: () => queryClient.cancelQueries({ queryKey }),
    onSuccess: (payment) => queryClient.setQueryData(queryKey, payment),
  });
}
