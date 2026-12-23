import { useTranslation } from "react-i18next";
import { Notice } from "@/components/Notice";
import { PageTitle } from "@/components/PageTitle";
import { useOrganisation } from "@/lib/organisation";
import { ApiKeys } from "./ApiKeys";
import { Deliveries } from "./Deliveries";
import { Webhooks } from "./Webhooks";

export function IntegrationsPage() {
  const { t } = useTranslation("integrations");
  const { can } = useOrganisation();
  return (
    <div className="grid gap-12">
      <header className="grid gap-2">
        <PageTitle>{t("title")}</PageTitle>
        <p className="text-ink-soft max-w-prose">{t("intro")}</p>
      </header>
      {can("manage_integrations") ? (
        <>
          <ApiKeys />
          <Webhooks />
          <Deliveries />
        </>
      ) : (
        <Notice tone="problem">{t("common:errors.forbidden")}</Notice>
      )}
    </div>
  );
}
