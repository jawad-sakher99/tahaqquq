import { formatAmount, isolate } from "@/lib/format";
import type { RequestSummary } from "@/lib/payments";
import type { Reason, Transaction } from "./api";

const AMOUNT = /^\d+\.\d{3}$/;

/** The values a reason sentence can use. What the engine recorded wins; the screen's own data fills the gaps. */
export function reasonValues(reason: Reason, transaction: Transaction, request: RequestSummary) {
  const values: Record<string, string> = {
    received: transaction.amount,
    expected: request.remaining,
    reference: request.reference,
    name: request.payer_name,
    ...reason,
  };
  return Object.fromEntries(
    Object.entries(values).map(([key, value]) => [
      key,
      AMOUNT.test(value) ? formatAmount(value) : isolate(value),
    ]),
  );
}
