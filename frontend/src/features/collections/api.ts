import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { api } from "@/lib/api";
import { useOrganisation } from "@/lib/organisation";

export const STATUSES = ["draft", "open", "closed"] as const;
export type CollectionStatus = (typeof STATUSES)[number];

export interface Collection {
  id: string;
  title: string;
  cliq_alias: string;
  status: CollectionStatus;
  opens_at: string | null;
  closes_at: string | null;
  created_at: string;
  personal_data_deleted_at: string | null;
  price_options: { id: string; label: string; amount: string }[];
  totals: { payers: number; expected: string; collected: string };
}

export interface CollectionInput {
  title: string;
  cliq_alias: string;
  opens_at: string | null;
  closes_at: string | null;
  price_options: { id: string | null; label: string; amount: string }[];
}

function useScope() {
  const { id } = useOrganisation();
  return { path: `/organisations/${id}/collections`, key: ["organisations", id, "collections"] };
}

export function useCollections(status: CollectionStatus | null) {
  const { path, key } = useScope();
  return useInfiniteQuery({
    queryKey: [...key, "list", status],
    queryFn: ({ pageParam, signal }) => {
      const query = new URLSearchParams();
      if (status) query.set("status", status);
      if (pageParam) query.set("cursor", pageParam);
      return api<{ items: Collection[]; next_cursor: string | null }>(`${path}?${query}`, { signal });
    },
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  });
}

export function useCollection(collectionId: string, refetchOnMount: boolean | "always" = true) {
  const { path, key } = useScope();
  return useQuery({
    queryKey: [...key, "detail", collectionId],
    queryFn: ({ signal }) => api<Collection>(`${path}/${collectionId}`, { signal }),
    refetchOnMount,
  });
}

/** Shows the server's answer at once and refreshes the lists. */
function useStoreCollection() {
  const { key } = useScope();
  const client = useQueryClient();
  return (collection: Collection) => {
    client.setQueryData([...key, "detail", collection.id], collection);
    void client.invalidateQueries({ queryKey: [...key, "list"] });
  };
}

/** Creates a collection, or replaces the one with this id. */
export function useSaveCollection(collectionId?: string) {
  const { path } = useScope();
  const store = useStoreCollection();
  return useMutation({
    mutationFn: (body: CollectionInput) =>
      collectionId
        ? api<Collection>(`${path}/${collectionId}`, { method: "PUT", body })
        : api<Collection>(path, { method: "POST", body }),
    onSuccess: store,
  });
}

export function useChangeStatus(collectionId: string) {
  const { path } = useScope();
  const store = useStoreCollection();
  return useMutation({
    mutationFn: (action: "open" | "close") =>
      api<Collection>(`${path}/${collectionId}/${action}`, { method: "POST" }),
    onSuccess: store,
  });
}

export function useExportPersonalData(collectionId: string) {
  const { path } = useScope();
  return useMutation({
    mutationFn: async () => {
      // A download link cannot renew an expired session or show an error, so an ordinary request goes first.
      await api(`${path}/${collectionId}`);
      const link = document.createElement("a");
      link.href = `/api${path}/${collectionId}/personal-data`;
      link.download = "";
      link.click();
    },
  });
}

export function useDeletePersonalData(collectionId: string) {
  const { id } = useOrganisation();
  const { path } = useScope();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (title: string) =>
      api<undefined>(`${path}/${collectionId}/delete-personal-data`, { method: "POST", body: { title } }),
    // Payers, transfers and suggestions on other pages change too.
    onSuccess: () => client.invalidateQueries({ queryKey: ["organisations", id] }),
  });
}
