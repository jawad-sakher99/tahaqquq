import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";
import { Amount } from "@/components/Amount";
import { Button, buttonClass } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Loading } from "@/components/Loading";
import { Notice } from "@/components/Notice";
import { PageTitle } from "@/components/PageTitle";
import { PayerList } from "@/features/payers/PayerList";
import { formatDate, formatDateTime } from "@/lib/format";
import { useOrganisation } from "@/lib/organisation";
import { useChangeStatus, useCollection, type Collection } from "./api";
import { PersonalData } from "./PersonalData";
import { StatusStamp } from "./StatusStamp";

export function CollectionPage() {
  const { collectionId = "" } = useParams();
  const { t, i18n } = useTranslation("collections");
  const { id, can } = useOrganisation();
  const collection = useCollection(collectionId);

  if (collection.isPending) return <Loading />;
  if (!collection.data) {
    return <ErrorNotice error={collection.error} onRetry={() => void collection.refetch()} />;
  }
  const data = collection.data;
  const deletedAt = data.personal_data_deleted_at;

  return (
    <div className="grid gap-8">
      <header className="grid gap-4">
        <Link
          to={`/app/${id}/collections`}
          className="text-carbon inline-flex min-h-11 items-center justify-self-start rounded-sm font-medium underline underline-offset-4"
        >
          {t("backToList")}
        </Link>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <PageTitle>{data.title}</PageTitle>
          <StatusStamp status={data.status} />
        </div>
        {can("manage_collections") && !deletedAt && (
          <Actions key={data.id} collection={data} organisationId={id} />
        )}
        {deletedAt && (
          <Notice>{t("personalData.deletedOn", { date: formatDate(deletedAt, i18n.language) })}</Notice>
        )}
      </header>

      <Details collection={data} />
      <PayerList collectionId={data.id} />
      {can("manage_organisation") && !deletedAt && <PersonalData key={data.id} collection={data} />}
    </div>
  );
}

function Actions({ collection, organisationId }: { collection: Collection; organisationId: string }) {
  const { t } = useTranslation("collections");
  const change = useChangeStatus(collection.id);
  const isOpen = collection.status === "open";
  const missing = [
    !collection.cliq_alias && t("missing.alias"),
    collection.price_options.length === 0 && t("missing.price"),
  ].filter((text) => text !== false);

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap gap-3">
        {isOpen ? (
          <Button variant="secondary" busy={change.isPending} onClick={() => change.mutate("close")}>
            {t("close")}
          </Button>
        ) : (
          <Button
            busy={change.isPending}
            disabled={missing.length > 0}
            aria-describedby="open-note"
            onClick={() => change.mutate("open")}
          >
            {t(collection.status === "closed" ? "reopen" : "open")}
          </Button>
        )}
        <Link
          to={`/app/${organisationId}/collections/${collection.id}/edit`}
          className={buttonClass("secondary")}
        >
          {t("edit")}
        </Link>
      </div>
      {missing.length > 0 ? (
        <div id="open-note" className="text-review">
          <p>{t("missing.intro")}</p>
          <ul className="list-disc ps-6">
            {missing.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </div>
      ) : (
        <p id="open-note" className="text-ink-soft max-w-prose text-sm">
          {t(`statusNote.${collection.status}`)}
        </p>
      )}
      {change.isError && <ErrorNotice error={change.error} namespace="collections" />}
    </div>
  );
}

function Details({ collection }: { collection: Collection }) {
  const { t, i18n } = useTranslation("collections");
  const { totals, price_options: prices, opens_at: opensAt, closes_at: closesAt } = collection;
  return (
    <div className="border-rule bg-surface grid rounded-md border md:grid-cols-2">
      <dl className="grid content-start gap-4 p-5">
        <Row label={t("collected")}>
          <span className="text-2xl font-semibold">
            <Amount value={totals.collected} currency />
          </span>
        </Row>
        <Row label={t("expected")}>
          <Amount value={totals.expected} currency />
        </Row>
        <Row label={t("payersLabel")}>{t("payers", { count: totals.payers })}</Row>
      </dl>
      <dl className="border-rule grid content-start gap-4 border-t border-dashed p-5 md:border-s md:border-t-0">
        <Row label={t("alias")}>
          {collection.cliq_alias ? (
            <bdi dir="ltr" className="font-semibold break-all">
              {collection.cliq_alias}
            </bdi>
          ) : (
            t("notSet")
          )}
        </Row>
        <Row label={t("prices")}>
          {prices.length === 0
            ? t("notSet")
            : prices.map((price) => (
                <span key={price.id} className="flex justify-between gap-4">
                  <bdi className="min-w-0 break-words">{price.label}</bdi>
                  <Amount value={price.amount} currency />
                </span>
              ))}
        </Row>
        {opensAt && <Row label={t("opensAt")}>{formatDateTime(opensAt, i18n.language)}</Row>}
        {closesAt && <Row label={t("closesAt")}>{formatDateTime(closesAt, i18n.language)}</Row>}
      </dl>
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-ink-soft text-sm">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
