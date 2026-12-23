import { formatAmount } from "@/lib/format";
import type { Reason, RequestSummary, Transaction } from "./api";

/** Keeps a name or a code in one piece inside a sentence that runs in the other direction. */
export const isolate = (text: string) => `\u2068${text}\u2069`;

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
