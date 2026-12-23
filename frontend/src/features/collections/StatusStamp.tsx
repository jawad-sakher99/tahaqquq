import { useTranslation } from "react-i18next";
import { cx } from "@/lib/cx";
import type { CollectionStatus } from "./api";

const INKS: Record<CollectionStatus, string> = {
  draft: "text-review",
  open: "text-matched",
  closed: "text-ink-soft",
};

export function StatusStamp({ status }: { status: CollectionStatus }) {
  const { t } = useTranslation("collections");
  return (
    <span
      className={cx(
        "inline-block rounded-sm border border-current px-2 py-0.5 text-sm font-medium",
        INKS[status],
      )}
    >
      {t(`status.${status}`)}
    </span>
  );
}
