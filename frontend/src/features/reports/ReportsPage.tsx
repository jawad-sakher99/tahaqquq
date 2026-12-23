import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { PageTitle } from "@/components/PageTitle";
import { Tabs } from "@/components/Tabs";
import { PayersReport } from "./PayersReport";
import { ReconciliationReport } from "./ReconciliationReport";

export function ReportsPage() {
  const { t } = useTranslation("reports");
  const [params] = useSearchParams();
  const view = params.get("view") === "statement" ? "statement" : "payers";
  return (
    <div className="grid gap-6">
      <PageTitle>{t("title")}</PageTitle>
      <Tabs
        label={t("tabs.label")}
        tabs={(["payers", "statement"] as const).map((name) => ({
          to: name === "statement" ? "?view=statement" : "?",
          label: t(`tabs.${name}`),
          current: name === view,
        }))}
      />
      {view === "statement" ? <ReconciliationReport /> : <PayersReport />}
    </div>
  );
}
