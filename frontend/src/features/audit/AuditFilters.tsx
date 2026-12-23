import { useId } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Field, INPUT_CLASS } from "@/components/Field";
import { ACTIONS } from "./actions";
import type { Filter } from "./api";

interface AuditFiltersProps {
  filters: Partial<Record<Filter, string>>;
  onChange: (filter: Filter, value: string) => void;
  onClear: () => void;
}

export function AuditFilters({ filters, onChange, onClear }: AuditFiltersProps) {
  const { t } = useTranslation("audit");
  const actionId = useId();
  return (
    <section aria-label={t("filters.label")} className="grid gap-4">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-[2fr_1fr_1fr]">
        <div className="grid gap-1.5 sm:col-span-2 lg:col-span-1">
          <label htmlFor={actionId} className="font-medium">
            {t("filters.action")}
          </label>
          <select
            id={actionId}
            className={INPUT_CLASS}
            value={filters.action ?? ""}
            onChange={(event) => onChange("action", event.target.value)}
          >
            <option value="">{t("filters.anyAction")}</option>
            {ACTIONS.map((action) => (
              <option key={action} value={action}>
                {t(`actions.${action}`)}
              </option>
            ))}
          </select>
        </div>
        <Field
          label={t("filters.from")}
          type="date"
          max={filters.to}
          value={filters.from ?? ""}
          onChange={(event) => onChange("from", event.target.value)}
        />
        <Field
          label={t("filters.to")}
          type="date"
          min={filters.from}
          value={filters.to ?? ""}
          onChange={(event) => onChange("to", event.target.value)}
        />
      </div>
      {Object.keys(filters).length > 0 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {filters.actor && <p>{t("filters.oneActor")}</p>}
          {filters.target && <p>{t("filters.oneTarget")}</p>}
          <Button variant="quiet" onClick={onClear}>
            {t("filters.clear")}
          </Button>
        </div>
      )}
    </section>
  );
}
