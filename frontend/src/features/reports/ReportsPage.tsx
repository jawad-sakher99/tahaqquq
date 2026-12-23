import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { cx } from "@/lib/cx";
import { PayersReport } from "./PayersReport";
import { ReconciliationReport } from "./ReconciliationReport";

export function ReportsPage() {
  const { t } = useTranslation("reports");
  const [params] = useSearchParams();
  const view = params.get("view") === "statement" ? "statement" : "payers";
  return (
    <div className="grid gap-6 py-6">
      <h1 className="text-3xl">{t("title")}</h1>
      <nav aria-label={t("tabs.label")} className="border-rule flex flex-wrap gap-x-2 border-b">
        {(["payers", "statement"] as const).map((name) => (
          <Link
            key={name}
            to={name === "statement" ? "?view=statement" : "?"}
            aria-current={name === view ? "page" : undefined}
            className={cx(
              "-mb-px inline-flex min-h-11 items-center border-b-2 px-3",
              name === view
                ? "border-carbon text-carbon font-medium"
                : "text-ink-soft hover:text-ink border-transparent",
            )}
          >
            {t(`tabs.${name}`)}
          </Link>
        ))}
      </nav>
      {view === "statement" ? <ReconciliationReport /> : <PayersReport />}
    </div>
  );
}
