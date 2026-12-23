import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Loading } from "@/components/Loading";
import { api } from "@/lib/api";
import { cx } from "@/lib/cx";
import { formatDateTime } from "@/lib/format";
import { useOrganisation } from "@/lib/organisation";
import { ImportCounts } from "./ImportCounts";
import { ImportError } from "./ImportError";
import { isActive, type StatementImport } from "./types";

const STATUS_CLASS: Record<StatementImport["status"], string> = {
  uploaded: "text-review",
  queued: "text-carbon",
  running: "text-carbon",
  done: "text-matched",
  failed: "text-problem",
  cancelled: "text-ink-soft",
};

export function ImportHistory() {
  const { t, i18n } = useTranslation("imports");
  const { id, can } = useOrganisation();
  const queryClient = useQueryClient();
  const queryKey = ["organisations", id, "imports"];

  const imports = useInfiniteQuery({
    queryKey,
    queryFn: ({ pageParam, signal }) =>
      api<{ items: StatementImport[]; next_cursor: string | null }>(
        `/organisations/${id}/imports${pageParam ? `?cursor=${encodeURIComponent(pageParam)}` : ""}`,
        { signal },
      ),
    initialPageParam: "",
    getNextPageParam: (page) => page.next_cursor,
    refetchInterval: (query) =>
      query.state.data?.pages.some((page) => page.items.some(isActive)) ? 3000 : false,
  });

  const discard = useMutation({
    mutationFn: (importId: string) =>
      api(`/organisations/${id}/imports/${importId}/cancel`, { method: "POST" }),
    onSettled: () => queryClient.invalidateQueries({ queryKey, exact: true }),
  });

  const items = imports.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <section aria-labelledby="import-history" className="grid gap-3">
      <h2 id="import-history" className="text-xl">
        {t("history.title")}
      </h2>
      {imports.isPending && <Loading />}
      {imports.isError && <ImportError error={imports.error} onRetry={() => void imports.refetch()} />}
      {discard.isError && <ImportError error={discard.error} />}
      {imports.isSuccess && items.length === 0 && (
        <p className="text-ink-soft">
          {t(can("import_statements") ? "history.empty" : "history.emptyViewer")}
        </p>
      )}
      {items.length > 0 && (
        <ul className="border-rule divide-rule divide-y border-y">
          {items.map((item) => (
            <li key={item.id} className="grid gap-1 py-4">
              <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
                <span className="font-medium">{formatDateTime(item.created_at, i18n.language)}</span>
                <span className={cx("font-medium", STATUS_CLASS[item.status])}>
                  {t(`status.${item.status}`)}
                </span>
              </div>
              {item.status === "done" && <ImportCounts item={item} />}
              {item.status === "failed" && (
                <p className="text-ink-soft">
                  {t([`errors.${item.error ?? "none"}`, "result.failedUnknown"])}
                </p>
              )}
              {item.status === "uploaded" && (
                <div className="flex flex-wrap items-center justify-between gap-x-4">
                  <p className="text-ink-soft">{t("history.unfinished")}</p>
                  {can("import_statements") && (
                    <Button
                      variant="quiet"
                      busy={discard.isPending && discard.variables === item.id}
                      onClick={() => discard.mutate(item.id)}
                    >
                      {t("history.discard")}{" "}
                      <span className="sr-only">{formatDateTime(item.created_at, i18n.language)}</span>
                    </Button>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {imports.hasNextPage && (
        <Button
          variant="secondary"
          className="justify-self-start"
          busy={imports.isFetchingNextPage}
          onClick={() => void imports.fetchNextPage()}
        >
          {t("history.more")}
        </Button>
      )}
    </section>
  );
}
