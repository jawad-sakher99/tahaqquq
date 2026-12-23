import { useTranslation } from "react-i18next";
import type { StatementImport } from "./types";

export function ImportCounts({ item }: { item: StatementImport }) {
  const { t } = useTranslation("imports");
  return (
    <ul className="text-ink-soft flex flex-wrap gap-x-5 gap-y-1">
      <li>{t("counts.imported", { count: item.imported_rows })}</li>
      {item.duplicate_rows > 0 && <li>{t("counts.duplicate", { count: item.duplicate_rows })}</li>}
      {item.bad_rows > 0 && <li>{t("counts.bad", { count: item.bad_rows })}</li>}
    </ul>
  );
}
