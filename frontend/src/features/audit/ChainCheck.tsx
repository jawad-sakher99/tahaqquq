import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Notice } from "@/components/Notice";
import { useChainCheck, type ChainReport } from "./api";

export function ChainCheck({ organisationId }: { organisationId: string }) {
  const { t } = useTranslation("audit");
  const check = useChainCheck(organisationId);
  return (
    <section className="grid justify-items-start gap-3">
      <Button variant="secondary" busy={check.isPending} onClick={() => check.mutate()}>
        {check.isPending ? t("check.running") : t("check.button")}
      </Button>
      {check.isError && <ErrorNotice error={check.error} />}
      {check.data && <Result report={check.data} />}
    </section>
  );
}

function Result({ report }: { report: ChainReport }) {
  const { t } = useTranslation("audit");
  if (report.intact) {
    return (
      <Notice tone="success">
        <p className="font-medium">{t("check.intact", { count: report.checked })}</p>
        <p className="mt-1 text-sm">{t("check.limit")}</p>
      </Notice>
    );
  }
  return (
    <Notice tone="problem">
      <p className="font-medium">{t("check.broken")}</p>
      <p className="mt-1">
        {t(`check.reasons.${report.reason ?? "changed"}`, { position: report.broken_position })}
      </p>
      <p className="mt-1 text-sm">{t("check.next")}</p>
    </Notice>
  );
}
