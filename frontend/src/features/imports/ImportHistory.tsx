import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useRef } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Loading } from "@/components/Loading";
import { MoreButton } from "@/components/MoreButton";
import { Stamp, type Ink } from "@/components/Stamp";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useOrganisation } from "@/lib/organisation";
import { ImportCounts } from "./ImportCounts";
import { isActive, type StatementImport } from "./types";

const STATUS_INK: Record<StatementImport["status"], Ink> = {
  uploaded: "review",
  queued: "carbon",
  running: "carbon",
  done: "matched",
  failed: "problem",
  cancelled: "neutral",
};

export function ImportHistory() {
  const { t, i18n } = useTranslation("imports");
  const { id, can } = useOrganisation();
  const queryClient = useQueryClient();
  const heading = useRef<HTMLHeadingElement>(null);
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
      <h2 id="import-history" ref={heading} tabIndex={-1} className="text-xl outline-none">
        {t("history.title")}
      </h2>
      {imports.isPending && <Loading />}
      {imports.isError && (
        <ErrorNotice namespace="imports" error={imports.error} onRetry={() => void imports.refetch()} />
      )}
      {discard.isError && <ErrorNotice namespace="imports" error={discard.error} />}
      {imports.isSuccess && items.length === 0 && (
        <p className="text-ink-soft">
          {t(can("import_statements") ? "history.empty" : "history.emptyViewer")}
        </p>
      )}
      {items.length > 0 && (
        <ul className="border-rule bg-surface divide-rule divide-y rounded-md border">
          {items.map((item) => (
            <li key={item.id} className="grid gap-1 px-4 py-4">
              <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
                <span className="font-medium">{formatDateTime(item.created_at, i18n.language)}</span>
                <Stamp ink={STATUS_INK[item.status]}>{t(`status.${item.status}`)}</Stamp>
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
                      onClick={() =>
                        // The button disappears with the unfinished import.
                        discard.mutate(item.id, { onSuccess: () => heading.current?.focus() })
                      }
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
      <MoreButton list={imports} />
    </section>
  );
}
