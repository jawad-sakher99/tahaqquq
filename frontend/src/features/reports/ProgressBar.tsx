import type { Totals } from "./api";

/** The settled part of what is expected. The same amounts are always written beside it, so it is decoration. */
export function ProgressBar({ totals }: { totals: Totals }) {
  const expected = Number(totals.expected);
  const settled = expected > 0 ? 1 - Number(totals.outstanding) / expected : 0;
  return (
    <div aria-hidden className="bg-carbon-wash h-2 overflow-hidden rounded-sm">
      <div className="bg-carbon h-full" style={{ inlineSize: `${Math.max(0, settled) * 100}%` }} />
    </div>
  );
}
