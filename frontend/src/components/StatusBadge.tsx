import { useTranslation } from "react-i18next";
import { cx } from "@/lib/cx";

export type PaymentStatus = "unpaid" | "partial" | "paid" | "overpaid" | "refunded" | "cancelled";

const INKS: Record<PaymentStatus | "claimed", string> = {
  unpaid: "text-ink-soft",
  claimed: "text-carbon",
  partial: "text-review",
  paid: "text-matched",
  overpaid: "text-review",
  refunded: "text-ink-soft",
  cancelled: "text-ink-soft",
};

/** The calculated status. A payer's claim only changes how "unpaid" is worded, never the status. */
export function StatusBadge({ status, claimedAt }: { status: PaymentStatus; claimedAt?: string | null }) {
  const { t } = useTranslation("payers");
  const shown = status === "unpaid" && claimedAt ? "claimed" : status;
  return (
    <span
      className={cx(
        "inline-block rounded-sm border border-current px-2 py-0.5 text-sm font-medium",
        INKS[shown],
      )}
    >
      {t(`status.${shown}`)}
    </span>
  );
}
