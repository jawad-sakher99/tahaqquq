import { useTranslation } from "react-i18next";
import { Notice } from "@/components/Notice";
import { useOrganisation } from "@/lib/organisation";
import { ApiKeys } from "./ApiKeys";
import { Deliveries } from "./Deliveries";
import { Webhooks } from "./Webhooks";

export function IntegrationsPage() {
  const { t } = useTranslation("integrations");
  const { can } = useOrganisation();
  return (
    <div className="grid gap-12 py-6">
      <header className="grid gap-2">
        <h1 className="text-3xl">{t("title")}</h1>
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
