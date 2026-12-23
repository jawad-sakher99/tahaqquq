export type PaymentStatus = "unpaid" | "partial" | "paid" | "overpaid" | "refunded" | "cancelled";

/** A payment request as every list shows it. */
export interface RequestSummary {
  id: string;
  reference: string;
  payer_name: string;
  collection_id: string;
  collection_title: string;
  amount_due: string;
  paid: string;
  remaining: string;
  status: PaymentStatus;
  claimed_at: string | null;
}
