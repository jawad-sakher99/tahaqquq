import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { api } from "@/lib/api";
import { useOrganisation } from "@/lib/organisation";

export const SCOPES = ["payment_requests:write", "payment_requests:read"] as const;
export type Scope = (typeof SCOPES)[number];

/** The API's names hold a colon, which i18next reads as a namespace. */
export const SCOPE_LABELS: Record<Scope, string> = {
  "payment_requests:write": "scopes.write",
  "payment_requests:read": "scopes.read",
};

export interface ApiKey {
  id: string;
  name: string;
  prefix: string;
  scopes: Scope[];
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface Webhook {
  id: string;
  url: string;
  enabled: boolean;
  created_at: string;
}

export interface Delivery {
  id: string;
  webhook_id: string;
  url: string;
  event: "payment.updated" | "test";
  reference: string | null;
  status: "pending" | "delivered" | "failed";
  attempts: number;
  response_code: number | null;
  last_error: string | null;
  created_at: string;
  next_attempt_at: string | null;
  delivered_at: string | null;
}

interface DeliveryPage {
  items: Delivery[];
  next_cursor: string | null;
}

function useList<T>(path: string) {
  const { id } = useOrganisation();
  return useQuery({
    queryKey: ["organisations", id, "integrations", path],
    queryFn: ({ signal }) => api<{ items: T[] }>(`/organisations/${id}/${path}`, { signal }),
    select: (page) => page.items,
  });
}

export const useApiKeys = () => useList<ApiKey>("api-keys");
export const useWebhooks = () => useList<Webhook>("webhooks");

export function useDeliveries() {
  const { id } = useOrganisation();
  return useInfiniteQuery({
    queryKey: ["organisations", id, "integrations", "webhook-deliveries"],
    queryFn: ({ pageParam, signal }) =>
      api<DeliveryPage>(
        `/organisations/${id}/webhook-deliveries${pageParam ? `?cursor=${encodeURIComponent(pageParam)}` : ""}`,
        { signal },
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    // A message that was just sent gets its result within seconds. Retries take minutes, so they do not poll.
    refetchInterval: (query) =>
      query.state.data?.pages.some((page) =>
        page.items.some((delivery) => delivery.status === "pending" && delivery.attempts === 0),
      )
        ? 4000
        : false,
  });
}

/** Every change here can show up in another list, so all of them are read again. */
function useChange<Input, Output>(send: (base: string, input: Input) => Promise<Output>) {
  const { id } = useOrganisation();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: Input) => send(`/organisations/${id}`, input),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["organisations", id, "integrations"] }),
    // Some answers hold a secret. It should not outlive the page that shows it.
    gcTime: 0,
  });
}

export const useCreateApiKey = () =>
  useChange((base, body: { name: string; scopes: Scope[] }) =>
    api<{ api_key: ApiKey; secret: string }>(`${base}/api-keys`, { method: "POST", body }),
  );

export const useRevokeApiKey = () =>
  useChange((base, keyId: string) => api<undefined>(`${base}/api-keys/${keyId}/revoke`, { method: "POST" }));

export const useCreateWebhook = () =>
  useChange((base, url: string) =>
    api<{ webhook: Webhook; secret: string }>(`${base}/webhooks`, { method: "POST", body: { url } }),
  );

export const useUpdateWebhook = () =>
  useChange((base, { id, ...body }: { id: string; url?: string; enabled?: boolean }) =>
    api<Webhook>(`${base}/webhooks/${id}`, { method: "PATCH", body }),
  );

export const useDeleteWebhook = () =>
  useChange((base, webhookId: string) =>
    api<undefined>(`${base}/webhooks/${webhookId}`, { method: "DELETE" }),
  );

export const useSendTest = () =>
  useChange((base, webhookId: string) =>
    api<unknown>(`${base}/webhooks/${webhookId}/test`, { method: "POST" }),
  );

export const useResend = () =>
  useChange((base, deliveryId: string) =>
    api<unknown>(`${base}/webhook-deliveries/${deliveryId}/resend`, { method: "POST" }),
  );
