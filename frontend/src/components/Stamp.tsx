import { cx } from "@/lib/cx";

const INKS = {
  neutral: "text-ink-soft",
  carbon: "text-carbon",
  matched: "text-matched",
  review: "text-review",
  problem: "text-problem",
};

export type Ink = keyof typeof INKS;

/** A state, printed like a rubber stamp. Every status in the app looks like this. */
export function Stamp({ ink, children }: { ink: Ink; children: string }) {
  return (
    <span
      className={cx(
        "inline-block shrink-0 rounded-sm border border-current px-2 py-0.5 text-sm font-medium",
        INKS[ink],
      )}
    >
      {children}
    </span>
  );
}
