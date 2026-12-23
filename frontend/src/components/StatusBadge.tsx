import { useTranslation } from "react-i18next";
import type { PaymentStatus } from "@/lib/payments";
import { Stamp, type Ink } from "./Stamp";

const INKS: Record<PaymentStatus | "claimed", Ink> = {
  unpaid: "neutral",
  claimed: "carbon",
  partial: "review",
  paid: "matched",
  overpaid: "review",
  refunded: "neutral",
  cancelled: "neutral",
};

/** The calculated status. A payer's claim only changes how "unpaid" is worded, never the status. */
export function StatusBadge({ status, claimed }: { status: PaymentStatus; claimed: boolean }) {
  const { t } = useTranslation("payers");
  const shown = status === "unpaid" && claimed ? "claimed" : status;
  return <Stamp ink={INKS[shown]}>{t(`status.${shown}`)}</Stamp>;
}
