import { useId } from "react";
import { useTranslation } from "react-i18next";
import { INPUT_CLASS } from "@/components/Field";
import type { Role } from "@/lib/organisation";

const ROLES: Role[] = ["owner", "treasurer", "viewer"];

export function RoleSelect({ value, onChange }: { value: Role; onChange: (role: Role) => void }) {
  const { t } = useTranslation("organisations");
  const id = useId();
  return (
    <div className="grid content-start gap-1.5">
      <label htmlFor={id} className="font-medium">
        {t("fields.role")}
      </label>
      <select
        id={id}
        aria-describedby={`${id}-note`}
        value={value}
        onChange={(event) => onChange(event.target.value as Role)}
        className={INPUT_CLASS}
      >
        {ROLES.map((role) => (
          <option key={role} value={role}>
            {t(`roles.${role}`)}
          </option>
        ))}
      </select>
      <p id={`${id}-note`} className="text-ink-soft text-sm">
        {t(`roleHints.${value}`)}
      </p>
    </div>
  );
}
