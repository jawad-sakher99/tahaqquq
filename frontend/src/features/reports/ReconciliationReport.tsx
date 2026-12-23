import type { ReactNode, SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { Button, buttonClass } from "@/components/Button";
import { Field } from "@/components/Field";
import { Loading } from "@/components/Loading";
import { Notice } from "@/components/Notice";
import { cx } from "@/lib/cx";
import { useOrganisation } from "@/lib/organisation";
import { useErrorMessage } from "@/lib/useErrorMessage";
import { Amount } from "./Amount";
import { isPositive, useReconciliation, type Part, type Reconciliation } from "./api";
import { DownloadButton } from "./DownloadButton";

export function ReconciliationReport() {
  const { t } = useTranslation("reports");
  const message = useErrorMessage("reports");
  const [params, setParams] = useSearchParams();
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  const period = new URLSearchParams({ ...(from && { from }), ...(to && { to }) }).toString();
  const report = useReconciliation(period);

  function show(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = new URLSearchParams({ view: "statement" });
    for (const [name, value] of new FormData(event.currentTarget)) {
      if (typeof value === "string" && value) next.set(name, value);
    }
    setParams(next);
  }

  return (
    <div className="grid gap-8">
      <form
        key={period}
        onSubmit={show}
        className="grid max-w-2xl items-end gap-4 sm:grid-cols-[1fr_1fr_auto]"
      >
        <Field
          type="date"
          name="from"
          label={t("period.from")}
          defaultValue={from}
          min="2000-01-01"
          max="2100-01-01"
        />
        <Field
          type="date"
          name="to"
          label={t("period.to")}
          defaultValue={to}
          min="2000-01-01"
          max="2100-01-01"
        />
        <Button type="submit" variant="secondary">
          {t("period.show")}
        </Button>
        <p className="text-ink-soft text-sm sm:col-span-3">{t("period.hint")}</p>
      </form>
      {report.isPending && <Loading />}
      {report.isError && (
        <Notice tone="problem">
          <p>{message(report.error)}</p>
          <Button variant="danger" className="mt-3" onClick={() => void report.refetch()}>
            {t("retry")}
          </Button>
        </Notice>
      )}
      {report.isSuccess &&
        (report.data.incoming.count + report.data.outgoing.count === 0 ? (
          <NoTransfers filtered={period !== ""} />
        ) : (
          <>
            <Statement report={report.data} />
            <DownloadButton report="reconciliation" query={period} fileName={t("tabs.statement")} />
          </>
        ))}
    </div>
  );
}

function NoTransfers({ filtered }: { filtered: boolean }) {
  const { t } = useTranslation("reports");
  const { id, can } = useOrganisation();
  return (
    <section className="grid max-w-prose justify-items-start gap-4">
      <h2 className="text-xl">{t(filtered ? "noTransfers.filteredTitle" : "noTransfers.title")}</h2>
      <p className="text-ink-soft">{t(filtered ? "noTransfers.filteredBody" : "noTransfers.body")}</p>
      {filtered ? (
        <Link to="?view=statement" className={buttonClass("secondary")}>
          {t("noTransfers.showAll")}
        </Link>
      ) : (
        can("import_statements") && (
          <Link to={`/app/${id}/imports`} className={buttonClass()}>
            {t("noTransfers.action")}
          </Link>
        )
      )}
    </section>
  );
}

/** Written like a sum on paper: the parts, a line, the total under it, and what is left over. */
function Statement({ report }: { report: Reconciliation }) {
  const { t } = useTranslation("reports");
  const { id, can } = useOrganisation();
  const balanced = Number(report.difference) === 0;
  const link = (to: string, text: string) => (
    <Link to={`/app/${id}/${to}`} className="text-carbon underline underline-offset-4">
      <bdi>{text}</bdi>
    </Link>
  );
  const reviewLink = (state: string, text: string) =>
    can("review") ? link(`review?state=${state}`, text) : text;
  return (
    <div className="border-rule bg-surface grid max-w-2xl gap-6 rounded-md border p-4 sm:p-6">
      <table className="w-full">
        <caption className="pb-4 text-start text-xl font-semibold">{t("statement.title")}</caption>
        <thead className="text-ink-soft text-sm">
          <tr>
            <th scope="col" className="pb-2 text-start font-normal">
              {t("statement.item")}
            </th>
            <th scope="col" className="pb-2 text-end font-normal">
              {t("statement.amount")}
            </th>
          </tr>
        </thead>
        <tbody>
          <Row label={t("statement.incoming")} part={report.incoming} className="text-lg font-semibold" />
        </tbody>
        <tbody className="border-rule border-t">
          {report.allocated.map((part) => (
            <Row
              key={part.collection_id}
              label={link(`reports?collection=${part.collection_id}`, part.title)}
              part={part}
              note={
                isPositive(part.on_cancelled) && (
                  <>
                    {t("statement.onCancelled")} <Amount value={part.on_cancelled} currency />
                  </>
                )
              }
            />
          ))}
          <Row label={t("statement.partlyAllocated")} part={report.partly_allocated} />
          <Row label={reviewLink("suggested", t("statement.inReview"))} part={report.in_review} />
          <Row label={reviewLink("unmatched", t("statement.unmatched"))} part={report.unmatched} />
          <Row label={reviewLink("dismissed", t("statement.dismissed"))} part={report.dismissed} />
        </tbody>
        <tfoot className="border-ink border-t-4 border-double">
          <tr className="text-lg font-semibold">
            <th scope="row" className="py-2 pe-4 text-start">
              {t("statement.explained")}
            </th>
            <td className="py-2 text-end">
              <Amount value={report.explained} />
            </td>
          </tr>
          <tr className={cx("font-medium", balanced ? "text-matched" : "text-problem")}>
            <th scope="row" className="py-1 pe-4 text-start font-medium">
              {t(balanced ? "statement.balanced" : "statement.difference")}
            </th>
            <td className="py-1 text-end">
              <Amount value={report.difference} />
            </td>
          </tr>
        </tfoot>
      </table>
      {!balanced && <Notice tone="problem">{t("statement.differenceHelp")}</Notice>}
      <dl className="border-rule grid gap-1 border-t border-dashed pt-4">
        <div className="flex flex-wrap justify-between gap-x-6">
          <dt>{t("statement.outgoing")}</dt>
          <dd>
            <Amount value={report.outgoing.amount} />
          </dd>
        </div>
        <dd className="text-ink-soft text-sm">
          {t("statement.transfers", { count: report.outgoing.count })}. {t("statement.outgoingNote")}
        </dd>
      </dl>
    </div>
  );
}

function Row({
  label,
  part,
  note,
  className,
}: {
  label: ReactNode;
  part: Part;
  note?: ReactNode;
  className?: string;
}) {
  const { t } = useTranslation("reports");
  return (
    <tr className={cx("align-baseline", className)}>
      <th scope="row" className="py-2 pe-4 text-start font-[inherit] wrap-anywhere">
        {label}
        <span className="text-ink-soft block text-sm font-normal">
          {t("statement.transfers", { count: part.count })}
          {note && <span className="block">{note}</span>}
        </span>
      </th>
      <td className="py-2 text-end">
        <Amount value={part.amount} />
      </td>
    </tr>
  );
}
