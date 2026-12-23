import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { Button, buttonClass } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Loading } from "@/components/Loading";
import { cx } from "@/lib/cx";
import { formatAmount } from "@/lib/format";
import { useOrganisation } from "@/lib/organisation";
import { STATUSES, useCollections, type Collection } from "./api";
import { StatusStamp } from "./StatusStamp";

export function CollectionsPage() {
  const { t } = useTranslation("collections");
  const { id, can } = useOrganisation();
  const [search] = useSearchParams();
  const status = STATUSES.find((known) => known === search.get("status")) ?? null;
  const list = useCollections(status);
  const items = list.data?.pages.flatMap((page) => page.items) ?? [];
  const newLink = can("manage_collections") && (
    <Link to={`/app/${id}/collections/new`} className={buttonClass()}>
      {t("new")}
    </Link>
  );

  return (
    <div className="grid gap-6 py-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-3xl">{t("title")}</h1>
        {items.length > 0 && newLink}
      </div>

      <nav aria-label={t("filter")} className="border-rule flex flex-wrap gap-x-2 border-b">
        {[null, ...STATUSES].map((value) => (
          <Link
            key={value ?? "all"}
            to={value ? `?status=${value}` : "?"}
            aria-current={value === status ? "page" : undefined}
            className={cx(
              "-mb-px inline-flex min-h-11 items-center border-b-2 px-3",
              value === status
                ? "border-carbon text-carbon font-medium"
                : "text-ink-soft hover:text-ink border-transparent",
            )}
          >
            {t(value ? `status.${value}` : "all")}
          </Link>
        ))}
      </nav>

      {list.isPending && <Loading />}
      {list.isError && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isSuccess && items.length === 0 && (
        <section className="grid max-w-prose justify-items-start gap-4 py-6">
          <h2 className="text-xl">{t(status ? "empty.filteredTitle" : "empty.title")}</h2>
          <p className="text-ink-soft">{t(status ? "empty.filteredBody" : "empty.body")}</p>
          {status ? (
            <Link to="?" className={buttonClass("secondary")}>
              {t("empty.showAll")}
            </Link>
          ) : (
            newLink
          )}
        </section>
      )}
      {items.length > 0 && (
        <ul className="border-rule bg-surface divide-rule divide-y rounded-md border">
          {items.map((collection) => (
            <CollectionRow key={collection.id} collection={collection} organisationId={id} />
          ))}
        </ul>
      )}
      {list.hasNextPage && (
        <Button
          variant="secondary"
          className="justify-self-center"
          busy={list.isFetchingNextPage}
          onClick={() => void list.fetchNextPage()}
        >
          {t("more")}
        </Button>
      )}
    </div>
  );
}

function CollectionRow({ collection, organisationId }: { collection: Collection; organisationId: string }) {
  const { t } = useTranslation("collections");
  const { payers, expected, collected } = collection.totals;
  return (
    <li>
      <Link
        to={`/app/${organisationId}/collections/${collection.id}`}
        className="hover:bg-carbon-wash grid gap-2 px-4 py-4 sm:grid-cols-[1fr_auto] sm:items-center sm:gap-6"
      >
        <span className="grid min-w-0 justify-items-start gap-1.5">
          <span className="max-w-full font-semibold break-words">{collection.title}</span>
          <span className="flex flex-wrap items-center gap-3">
            <StatusStamp status={collection.status} />
            <span className="text-ink-soft text-sm">{t("payers", { count: payers })}</span>
          </span>
        </span>
        <span className="sm:text-end">
          <span className="block font-semibold tabular-nums">
            <bdi dir="ltr">{formatAmount(collected)}</bdi> {t("currency")}
          </span>
          <span className="text-ink-soft block text-sm tabular-nums">
            {t("ofExpected")} <bdi dir="ltr">{formatAmount(expected)}</bdi> {t("currency")}
          </span>
        </span>
      </Link>
    </li>
  );
}
