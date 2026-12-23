import type { ReactNode } from "react";
import { cx } from "@/lib/cx";

const TONES = {
  info: "bg-carbon-wash text-ink",
  success: "bg-matched-wash text-matched",
  warning: "bg-review-wash text-review",
  problem: "bg-problem-wash text-problem",
};

export function Notice({ tone = "info", children }: { tone?: keyof typeof TONES; children: ReactNode }) {
  return (
    <div role={tone === "problem" ? "alert" : "status"} className={cx("rounded-md px-4 py-3", TONES[tone])}>
      {children}
    </div>
  );
}
