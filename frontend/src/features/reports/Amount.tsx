import { useTranslation } from "react-i18next";
import { formatAmount } from "@/lib/format";

export function Amount({ value, currency = false }: { value: string; currency?: boolean }) {
  const { t } = useTranslation();
  return (
    <span className="whitespace-nowrap tabular-nums">
      <bdi dir="ltr">{formatAmount(value)}</bdi>
      {currency && ` ${t("currency")}`}
    </span>
  );
}
