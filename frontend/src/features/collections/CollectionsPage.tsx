import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { Amount } from "@/components/Amount";
import { buttonClass } from "@/components/Button";
import { EmptyState } from "@/components/EmptyState";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Loading } from "@/components/Loading";
import { MoreButton } from "@/components/MoreButton";
import { PageTitle } from "@/components/PageTitle";
import { Tabs } from "@/components/Tabs";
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
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <PageTitle>{t("title")}</PageTitle>
        {items.length > 0 && newLink}
      </div>

      <Tabs
        label={t("filter")}
        tabs={[null, ...STATUSES].map((value) => ({
          to: value ? `?status=${value}` : "?",
          label: t(value ? `status.${value}` : "all"),
          current: value === status,
        }))}
      />

      {list.isPending && <Loading />}
      {list.isError && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isSuccess && items.length === 0 && (
        <EmptyState
          title={t(status ? "empty.filteredTitle" : "empty.title")}
          body={t(status ? "empty.filteredBody" : "empty.body")}
        >
          {status ? (
            <Link to="?" className={buttonClass("secondary")}>
              {t("empty.showAll")}
            </Link>
          ) : (
            newLink
          )}
        </EmptyState>
      )}
      {items.length > 0 && (
        <ul className="border-rule bg-surface divide-rule divide-y rounded-md border">
          {items.map((collection) => (
            <CollectionRow key={collection.id} collection={collection} organisationId={id} />
          ))}
        </ul>
      )}
      <MoreButton list={list} />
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
          <bdi className="max-w-full font-semibold break-words">{collection.title}</bdi>
          <span className="flex flex-wrap items-center gap-3">
            <StatusStamp status={collection.status} />
            <span className="text-ink-soft text-sm">{t("payers", { count: payers })}</span>
          </span>
        </span>
        <span className="sm:text-end">
          <span className="block font-semibold">
            <Amount value={collected} currency />
          </span>
          <span className="text-ink-soft block text-sm">
            {t("ofExpected")} <Amount value={expected} currency />
          </span>
        </span>
      </Link>
    </li>
  );
}
