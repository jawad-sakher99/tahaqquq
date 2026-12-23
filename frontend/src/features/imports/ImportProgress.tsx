import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Button, buttonClass } from "@/components/Button";
import { Notice } from "@/components/Notice";
import { api } from "@/lib/api";
import { useOrganisation } from "@/lib/organisation";
import { ImportCounts } from "./ImportCounts";
import { ImportError } from "./ImportError";
import { StepHeading } from "./StepHeading";
import { isActive, type StatementImport } from "./types";

export function ImportProgress({ started, onClose }: { started: StatementImport; onClose: () => void }) {
  const { t } = useTranslation("imports");
  const { id } = useOrganisation();
  const progress = useQuery({
    queryKey: ["organisations", id, "imports", started.id],
    queryFn: ({ signal }) => api<StatementImport>(`/organisations/${id}/imports/${started.id}`, { signal }),
    initialData: started,
    refetchInterval: (query) => (query.state.data && !isActive(query.state.data) ? false : 1500),
  });
  const item = progress.data;

  return (
    <section className="grid gap-4">
      <StepHeading>{t("result.title")}</StepHeading>
      {progress.isError && <ImportError error={progress.error} onRetry={() => void progress.refetch()} />}
      {isActive(item) && (
        <p role="status" className="text-ink-soft flex items-center gap-3">
          <span
            className="border-rule border-t-carbon size-5 animate-spin rounded-full border-2"
            aria-hidden
          />
          {t(item.status === "queued" ? "result.queued" : "result.running")}
        </p>
      )}
      {item.status === "done" && (
        <>
          <Notice tone="success">{t("result.done", { count: item.imported_rows })}</Notice>
          <ImportCounts item={item} />
          <p className="max-w-prose">{t("result.next")}</p>
        </>
      )}
      {item.status === "failed" && (
        <Notice tone="problem">
          <p>{t([`errors.${item.error ?? "none"}`, "result.failedUnknown"])}</p>
          <p>{t("result.failedNext")}</p>
        </Notice>
      )}
      {item.status === "cancelled" && <Notice>{t("result.cancelled")}</Notice>}
      <div className="flex flex-wrap gap-3">
        {item.status === "done" && (
          <Link to={`/app/${id}/review`} className={buttonClass()}>
            {t("result.review")}
          </Link>
        )}
        <Button variant="secondary" onClick={onClose}>
          {t("result.back")}
        </Button>
      </div>
    </section>
  );
}
