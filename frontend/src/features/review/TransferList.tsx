import { memo, useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { cx } from "@/lib/cx";
import { formatAmount, formatDate } from "@/lib/format";
import type { ReviewItem } from "./api";

interface RowProps {
  item: ReviewItem;
  index: number;
  selected: boolean;
  onSelect: (id: string, index: number) => void;
}

const Row = memo(function Row({ item, index, selected, onSelect }: RowProps) {
  const { t, i18n } = useTranslation("review");
  const button = useRef<HTMLButtonElement>(null);
  const { transaction, suggestions } = item;
  const rule = suggestions[0]?.rule;

  useEffect(() => {
    if (selected) button.current?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  return (
    // The browser skips layout and paint for rows outside the view, which keeps long queues smooth.
    <li className="[contain-intrinsic-size:auto_5rem] [content-visibility:auto]">
      <button
        ref={button}
        type="button"
        aria-current={selected || undefined}
        onClick={() => onSelect(transaction.id, index)}
        className={cx(
          "grid w-full grid-cols-[minmax(0,1fr)_auto] gap-x-3 border-s-4 px-3 py-2.5 text-start -outline-offset-2",
          selected ? "border-carbon bg-carbon-wash" : "hover:bg-carbon-wash border-transparent",
        )}
      >
        <span className="truncate font-medium">
          <bdi>{transaction.sender_name || t("unknownSender")}</bdi>
        </span>
        <span dir="ltr" className="font-medium tabular-nums">
          {formatAmount(transaction.remaining)}
        </span>
        <span className={cx("truncate text-sm", rule === "M7" ? "text-problem" : "text-ink-soft")}>
          {rule ? t(`rules.${rule}`) : <bdi>{transaction.note}</bdi>}
        </span>
        <span className="text-ink-soft text-sm">{formatDate(transaction.booked_at, i18n.language)}</span>
      </button>
    </li>
  );
});

interface TransferListProps {
  items: ReviewItem[];
  selectedId: string | undefined;
  onSelect: (id: string, index: number) => void;
  hasMore: boolean;
  loadingMore: boolean;
  onMore: () => void;
}

/** Hidden on a phone, where Next and Previous walk through the same items. */
export function TransferList({
  items,
  selectedId,
  onSelect,
  hasMore,
  loadingMore,
  onMore,
}: TransferListProps) {
  const { t } = useTranslation("review");
  return (
    <nav
      aria-label={t("list")}
      className="border-rule bg-surface sticky top-4 hidden max-h-[calc(100dvh-2rem)] self-start overflow-y-auto rounded-md border lg:block"
    >
      <ol className="divide-rule divide-y">
        {items.map((item, index) => (
          <Row
            key={item.transaction.id}
            item={item}
            index={index}
            selected={item.transaction.id === selectedId}
            onSelect={onSelect}
          />
        ))}
      </ol>
      {hasMore && (
        <Button variant="quiet" className="w-full" busy={loadingMore} onClick={onMore}>
          {t("more")}
        </Button>
      )}
    </nav>
  );
}
