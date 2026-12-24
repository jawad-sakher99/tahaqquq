import { useInfiniteQuery } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { api } from "@/lib/api";

export interface AuditEvent {
  id: string;
  position: number;
  created_at: string;
  action: string;
  /** null: Tahaqquq did it by itself. An actor without an email is no longer a member. */
  actor: { id: string; email: string | null } | null;
  target_type: string;
  target_id: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  request_id: string | null;
}

interface AuditPage {
  items: AuditEvent[];
  next_cursor: string | null;
}

export interface ChainReport {
  intact: boolean;
  checked: number;
  last_hash: string;
  broken_position: number | null;
  reason: "empty" | "changed" | "missing" | "reordered" | null;
}

export const FILTERS = ["action", "actor", "target", "from", "to"] as const;
export type Filter = (typeof FILTERS)[number];

export function useAuditEvents(organisationId: string, filters: Partial<Record<Filter, string>>) {
  return useInfiniteQuery({
    queryKey: ["organisations", organisationId, "audit", filters],
    queryFn: ({ pageParam, signal }) => {
      const query = new URLSearchParams(filters);
      if (pageParam) query.set("cursor", pageParam);
      return api<AuditPage>(`/organisations/${organisationId}/audit-events?${query}`, { signal });
    },
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  });
}

/** Runs only when someone asks: it reads the whole log. */
export function useChainCheck(organisationId: string) {
  return useMutation({
    mutationFn: () => api<ChainReport>(`/organisations/${organisationId}/audit-events/verify`),
  });
}
