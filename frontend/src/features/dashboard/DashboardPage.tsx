import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { buttonClass } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Loading } from "@/components/Loading";
import { StatusBadge } from "@/components/StatusBadge";
import { Amount } from "@/features/reports/Amount";
import { isPositive, useDashboard, type Dashboard } from "@/features/reports/api";
import { ProgressBar } from "@/features/reports/ProgressBar";
import { formatAmount, formatDateTime } from "@/lib/format";
import { useOrganisation } from "@/lib/organisation";

export function DashboardPage() {
  const dashboard = useDashboard();
  if (dashboard.isPending) return <Loading />;
  if (dashboard.isError) {
    return <ErrorNotice error={dashboard.error} onRetry={() => void dashboard.refetch()} />;
  }
  const { data } = dashboard;
  // Cancelled requests expect nothing, so with only those left nobody "has paid".
  const hasRequests = isPositive(data.totals.expected);
  return (
    <div className="grid gap-10 py-6">
      {hasRequests ? <Answer data={data} /> : <NothingYet />}
      <NeedsYou data={data} hasRequests={hasRequests} />
      {hasRequests && (
        <div className="grid items-start gap-10 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <Owing data={data} />
          <Collections data={data} />
        </div>
      )}
    </div>
  );
}

function NothingYet() {
  const { t } = useTranslation("dashboard");
  const { id, can } = useOrganisation();
  const mayCreate = can("manage_collections");
  return (
    <section className="grid max-w-prose justify-items-start gap-4">
      <h1 className="text-3xl">{t("empty.title")}</h1>
      <p className="text-ink-soft">{t(mayCreate ? "empty.body" : "empty.viewer")}</p>
      {mayCreate && (
        <Link to={`/app/${id}/collections`} className={buttonClass()}>
          {t("empty.action")}
        </Link>
      )}
    </section>
  );
}

/** The page opens with the answer to the question people come with: who has not paid, and how much. */
function Answer({ data }: { data: Dashboard }) {
  const { t, i18n } = useTranslation("dashboard");
  const { totals, owing_count: count, last_import: last } = data;
  return (
    <section className="grid max-w-3xl gap-4">
      <h1 className="text-3xl sm:text-4xl">
        {count > 0 ? t("owe", { count, amount: formatAmount(totals.outstanding) }) : t("allPaid")}
      </h1>
      <ProgressBar totals={totals} />
      <p>
        {t("collected", {
          collected: formatAmount(totals.collected),
          expected: formatAmount(totals.expected),
        })}
      </p>
      {last?.status === "done" && last.finished_at && (
        <p className="text-ink-soft text-sm">
          {t("asOf", { date: formatDateTime(last.finished_at, i18n.language) })}
        </p>
      )}
    </section>
  );
}

function NeedsYou({ data, hasRequests }: { data: Dashboard; hasRequests: boolean }) {
  const { t } = useTranslation("dashboard");
  const { id, can } = useOrganisation();
  const { review, claimed, counts, totals, last_import: last } = data;
  const canImport = can("import_statements");
  const canReview = can("review");

  const tasks: { key: string; text: ReactNode; to: string; action: string; shown: boolean }[] = [
    {
      key: "failed",
      text: t("needs.importFailed"),
      to: "imports",
      action: t("needs.openImports"),
      shown: canImport && last?.status === "failed",
    },
    {
      key: "first",
      text: t("needs.noImport"),
      to: "imports",
      action: t("needs.import"),
      shown: canImport && hasRequests && last === null,
    },
    {
      key: "suggested",
      text: t("needs.suggested", { count: review.suggested }),
      to: "review?state=suggested",
      action: t("needs.review"),
      shown: canReview && review.suggested > 0,
    },
    {
      key: "unmatched",
      text: t("needs.unmatched", { count: review.unmatched }),
      to: "review?state=unmatched",
      action: t("needs.findPayer"),
      shown: canReview && review.unmatched > 0,
    },
    {
      key: "claimed",
      text: t("needs.claimed", { count: claimed }),
      to: canImport ? "imports" : "reports",
      action: t(canImport ? "needs.importNewer" : "needs.openReports"),
      shown: claimed > 0 && last !== null,
    },
    {
      key: "overpaid",
      text: t("needs.overpaid", { count: counts.overpaid, amount: formatAmount(totals.overpaid) }),
      to: "reports",
      action: t("needs.openReports"),
      shown: counts.overpaid > 0,
    },
    {
      key: "cancelled",
      text: t("needs.cancelled", { amount: formatAmount(totals.paid_on_cancelled) }),
      to: "reports",
      action: t("needs.openReports"),
      shown: isPositive(totals.paid_on_cancelled),
    },
  ].filter((task) => task.shown);

  if (tasks.length === 0) {
    return hasRequests ? <p className="text-matched font-medium">{t("needs.nothing")}</p> : null;
  }
  return (
    <section className="grid gap-3">
      <h2 className="text-xl">{t("needs.title")}</h2>
      <ul className="border-review bg-surface divide-rule divide-y rounded-e-md border-s-4">
        {tasks.map((task) => (
          <li
            key={task.key}
            className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1 px-4 py-2"
          >
            <span className="min-w-0">{task.text}</span>
            <Link to={`/app/${id}/${task.to}`} className={buttonClass("quiet", "-mx-4 sm:mx-0")}>
              {task.action}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Owing({ data }: { data: Dashboard }) {
  const { t } = useTranslation("dashboard");
  const { id } = useOrganisation();
  if (data.owing.length === 0) return null;
  return (
    <section className="grid gap-3">
      <h2 className="text-xl">{t("owing.title")}</h2>
      <ul className="border-rule bg-surface divide-rule divide-y rounded-md border">
        {data.owing.map((item) => (
          <li key={item.id}>
            <Link
              to={`/app/${id}/reports?collection=${item.collection_id}`}
              className="hover:bg-carbon-wash grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 px-4 py-3"
            >
              <span className="grid justify-items-start gap-1">
                <bdi className="max-w-full font-semibold break-words">{item.payer_name}</bdi>
                <bdi className="text-ink-soft max-w-full text-sm break-words">{item.collection_title}</bdi>
              </span>
              <span className="grid justify-items-end gap-1">
                <span className="font-semibold">
                  <Amount value={item.remaining} currency />
                </span>
                <StatusBadge status={item.status} claimed={item.claimed_at !== null} />
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {data.owing_count > data.owing.length && (
        <Link to={`/app/${id}/reports`} className={buttonClass("quiet", "justify-self-start")}>
          {t("owing.more", { count: data.owing_count - data.owing.length })}
        </Link>
      )}
    </section>
  );
}

function Collections({ data }: { data: Dashboard }) {
  const { t } = useTranslation("dashboard");
  const { id } = useOrganisation();
  const active = data.collections.filter(
    (collection) => collection.status === "open" || isPositive(collection.outstanding),
  );
  if (active.length === 0) return null;
  return (
    <section className="grid gap-3">
      <h2 className="text-xl">{t("collections.title")}</h2>
      <ul className="grid gap-5">
        {active.map((collection) => (
          <li key={collection.id} className="grid gap-1.5">
            <Link
              to={`/app/${id}/reports?collection=${collection.id}`}
              className="text-carbon font-medium break-words underline-offset-4 hover:underline"
            >
              <bdi>{collection.title}</bdi>
            </Link>
            <ProgressBar totals={collection} />
            <p className="text-ink-soft text-sm">
              {t("collected", {
                collected: formatAmount(collection.collected),
                expected: formatAmount(collection.expected),
              })}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}
