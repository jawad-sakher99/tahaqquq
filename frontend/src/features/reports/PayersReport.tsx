import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { buttonClass } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { INPUT_CLASS } from "@/components/Field";
import { Loading } from "@/components/Loading";
import { StatusBadge } from "@/components/StatusBadge";
import { formatAmount } from "@/lib/format";
import { useOrganisation } from "@/lib/organisation";
import { Amount } from "./Amount";
import {
  isPositive,
  useCollectionReport,
  useDashboard,
  type CollectionReport,
  type RequestSummary,
} from "./api";
import { DownloadButton } from "./DownloadButton";
import { ProgressBar } from "./ProgressBar";
import { ReminderButton } from "./ReminderButton";

export function PayersReport() {
  const { t } = useTranslation("reports");
  const { id } = useOrganisation();
  const [params, setParams] = useSearchParams();
  const dashboard = useDashboard();

  if (dashboard.isPending) return <Loading />;
  if (dashboard.isError) {
    return <ErrorNotice error={dashboard.error} onRetry={() => void dashboard.refetch()} />;
  }
  const { collections } = dashboard.data;
  const selected = params.get("collection") ?? collections[0]?.id;
  if (!selected) {
    return (
      <section className="grid max-w-prose justify-items-start gap-4 py-6">
        <h2 className="text-xl">{t("noCollections.title")}</h2>
        <p className="text-ink-soft">{t("noCollections.body")}</p>
        <Link to={`/app/${id}/collections`} className={buttonClass()}>
          {t("noCollections.action")}
        </Link>
      </section>
    );
  }
  return (
    <div className="grid gap-8">
      <label className="grid max-w-md gap-1.5">
        <span className="font-medium">{t("collection")}</span>
        <select
          className={INPUT_CLASS}
          value={selected}
          onChange={(event) => setParams({ collection: event.target.value })}
        >
          {collections.map((collection) => (
            <option key={collection.id} value={collection.id}>
              {collection.title}
            </option>
          ))}
        </select>
      </label>
      <Report key={selected} collectionId={selected} />
    </div>
  );
}

function Report({ collectionId }: { collectionId: string }) {
  const { t } = useTranslation("reports");
  const { id } = useOrganisation();
  const report = useCollectionReport(collectionId);

  if (report.isPending) return <Loading />;
  if (report.isError) return <ErrorNotice error={report.error} onRetry={() => void report.refetch()} />;

  const { data } = report;
  if (data.items.length === 0) {
    return (
      <section className="grid max-w-prose justify-items-start gap-4">
        <h2 className="text-xl">{t("noPayers.title")}</h2>
        <p className="text-ink-soft">{t("noPayers.body")}</p>
        <Link to={`/app/${id}/collections/${data.id}`} className={buttonClass()}>
          {t("noPayers.action")}
        </Link>
      </section>
    );
  }
  // The API puts those who still owe first.
  const owing = data.items.slice(0, data.owing_count);
  const settled = data.items.slice(data.owing_count);
  return (
    <>
      <Summary report={data} />
      <section className="grid gap-4">
        <h2 className="text-xl">
          {owing.length > 0 ? t("owing", { count: owing.length }) : t("nobodyOwes")}
        </h2>
        {owing.length > 0 && <PayerRows items={owing} alias={data.cliq_alias} />}
      </section>
      {settled.length > 0 && (
        <section className="grid gap-4">
          <h2 className="text-xl">{t("settled", { count: settled.length })}</h2>
          <PayerRows items={settled} alias={data.cliq_alias} />
        </section>
      )}
    </>
  );
}

function Summary({ report }: { report: CollectionReport }) {
  const { t } = useTranslation("reports");
  const { totals } = report;
  const lines = [
    ["expected", totals.expected, true],
    ["collected", totals.collected, true],
    ["outstanding", totals.outstanding, true],
    ["overpaid", totals.overpaid, isPositive(totals.overpaid)],
    ["refunded", totals.refunded, isPositive(totals.refunded)],
    ["paidOnCancelled", totals.paid_on_cancelled, isPositive(totals.paid_on_cancelled)],
  ] as const;
  return (
    <section aria-label={t("totals.label")} className="grid max-w-xl gap-4">
      <ProgressBar totals={totals} />
      <dl className="grid gap-1.5">
        {lines.map(
          ([name, amount, shown]) =>
            shown && (
              <div key={name} className="flex flex-wrap justify-between gap-x-6">
                <dt>{t(`totals.${name}`)}</dt>
                <dd className="font-medium">
                  <Amount value={amount} currency />
                </dd>
              </div>
            ),
        )}
      </dl>
      <DownloadButton report={`collections/${report.id}`} fileName={report.title} />
    </section>
  );
}

function PayerRows({ items, alias }: { items: RequestSummary[]; alias: string }) {
  const { t } = useTranslation("reports");
  return (
    <ul className="border-rule bg-surface divide-rule divide-y rounded-md border">
      {items.map((item) => (
        <li
          key={item.id}
          className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-3 px-4 py-3 sm:grid-cols-[minmax(0,1fr)_auto_12rem]"
        >
          <div className="grid justify-items-start gap-1.5">
            <bdi className="max-w-full font-semibold break-words">{item.payer_name}</bdi>
            <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <StatusBadge status={item.status} claimed={item.claimed_at !== null} />
              <bdi dir="ltr" className="text-ink-soft text-sm">
                {item.reference}
              </bdi>
            </span>
          </div>
          <dl className="text-end">
            <dt className="sr-only">{t("remaining")}</dt>
            <dd className="font-semibold">
              <Amount value={item.remaining} currency />
            </dd>
            <dt className="sr-only">{t("paidOfDue")}</dt>
            <dd className="text-ink-soft text-sm">
              {t("paidOf", { paid: formatAmount(item.paid), due: formatAmount(item.amount_due) })}
            </dd>
          </dl>
          {/* Someone whose money was refunded may no longer be expected to pay, so there is no ready message. */}
          {(item.status === "unpaid" || item.status === "partial") && (
            <div className="col-span-2 grid sm:col-span-1">
              <ReminderButton
                name={item.payer_name}
                message={t("reminder.message", {
                  name: item.payer_name,
                  amount: formatAmount(item.remaining),
                  collection: item.collection_title,
                  alias,
                  code: item.reference,
                })}
              />
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}
