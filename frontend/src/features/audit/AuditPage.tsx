import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Loading } from "@/components/Loading";
import { useOrganisation } from "@/lib/organisation";
import { FILTERS, useAuditEvents, type Filter } from "./api";
import { AuditFilters } from "./AuditFilters";
import { ChainCheck } from "./ChainCheck";
import { EventRow } from "./EventRow";

export function AuditPage() {
  const { t } = useTranslation("audit");
  const { id } = useOrganisation();
  // The filters live in the address, so a filtered log can be linked to and the back button undoes a filter.
  const [params, setParams] = useSearchParams();
  const filters: Partial<Record<Filter, string>> = {};
  for (const name of FILTERS) {
    const value = params.get(name);
    if (value) filters[name] = value;
  }
  const events = useAuditEvents(id, filters);
  const items = events.data?.pages.flatMap((page) => page.items) ?? [];

  const setFilter = (name: Filter, value: string) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (value) next.set(name, value);
      else next.delete(name);
      return next;
    });

  return (
    <div className="grid gap-8 py-6">
      <header className="grid gap-4">
        <h1 className="text-3xl">{t("title")}</h1>
        <p className="text-ink-soft max-w-prose">{t("intro")}</p>
        <ChainCheck key={id} organisationId={id} />
      </header>
      <AuditFilters filters={filters} onChange={setFilter} onClear={() => setParams({})} />
      {events.isPending && <Loading />}
      {events.isSuccess && items.length === 0 && (
        <p className="text-ink-soft py-8">{t(Object.keys(filters).length > 0 ? "emptyFiltered" : "empty")}</p>
      )}
      {items.length > 0 && (
        <ol aria-label={t("title")} className="border-rule border-t">
          {items.map((event) => (
            <EventRow key={event.id} event={event} onFilter={setFilter} />
          ))}
        </ol>
      )}
      {events.isError && (
        <ErrorNotice
          error={events.error}
          onRetry={() => void (events.isFetchNextPageError ? events.fetchNextPage() : events.refetch())}
        />
      )}
      {events.hasNextPage && !events.isError && (
        <Button
          variant="secondary"
          className="justify-self-center"
          busy={events.isFetchingNextPage}
          onClick={() => void events.fetchNextPage()}
        >
          {t("older")}
        </Button>
      )}
    </div>
  );
}
