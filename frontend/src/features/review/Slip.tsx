import { useId, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { StatusBadge } from "@/components/StatusBadge";
import { cx } from "@/lib/cx";
import { formatAmount, formatDate, isolate } from "@/lib/format";
import type { RequestSummary } from "@/lib/payments";
import type { Suggestion, Transaction } from "./api";
import { fromFils, toFils } from "./fils";
import { noteParts } from "./noteParts";
import { KeyCap } from "./ShortcutsDialog";
import { reasonValues } from "./text";

/** The statement row and the slips below it share these columns, so code sits under code and amount under amount. */
const COLUMNS =
  "grid grid-cols-[2.75rem_minmax(0,1fr)_auto] gap-x-3 gap-y-1 " +
  "@2xl:grid-cols-[2.75rem_minmax(0,1fr)_minmax(0,1.1fr)_7rem]";
const MIDDLE = "order-last col-span-2 col-start-2 @2xl:order-none @2xl:col-span-1 @2xl:col-start-auto";

function Amount({ value, equal, label }: { value: string; equal: boolean; label: string }) {
  return (
    <span className="grid justify-items-end">
      <span
        dir="ltr"
        className={cx(
          "rounded-sm px-1.5 text-lg font-semibold tabular-nums",
          equal && "bg-matched-wash text-matched",
        )}
      >
        {formatAmount(value)}
      </span>
      <span className="text-ink-soft px-1.5 text-sm">{label}</span>
    </span>
  );
}

const MARKS = {
  code: "bg-carbon-wash text-carbon font-semibold",
  wrong: "bg-problem-wash text-problem font-bold underline decoration-2 underline-offset-4",
};

interface StatementRowProps {
  transaction: Transaction;
  references: string[];
  amountFits: boolean;
}

export function StatementRow({ transaction, references, amountFits }: StatementRowProps) {
  const { t, i18n } = useTranslation("review");
  const partlyUsed = transaction.remaining !== transaction.amount;
  return (
    <div className={cx(COLUMNS, "px-3 py-4")}>
      <span className="col-start-2">
        <span className="block font-semibold break-words">
          <bdi>{transaction.sender_name || t("unknownSender")}</bdi>
        </span>
        <span className="text-ink-soft text-sm">{formatDate(transaction.booked_at, i18n.language)}</span>
      </span>
      <span className={cx(MIDDLE, "min-w-0")}>
        <span className="text-ink-soft block text-sm">{t("note")}</span>
        {transaction.note ? (
          <span dir="auto" className="block break-words">
            {noteParts(transaction.note, references).map(({ text, kind }, index) =>
              kind === "plain" ? (
                text
              ) : (
                <mark key={index} className={MARKS[kind]}>
                  {text}
                </mark>
              ),
            )}
          </span>
        ) : (
          <span className="text-ink-soft">{t("noNote")}</span>
        )}
        {transaction.bank_reference && (
          <span className="text-ink-soft block text-sm break-all">
            {t("bankReference")} <bdi dir="ltr">{transaction.bank_reference}</bdi>
          </span>
        )}
      </span>
      <Amount
        value={transaction.remaining}
        equal={amountFits}
        label={partlyUsed ? t("leftOf", { amount: formatAmount(transaction.amount) }) : t("arrived")}
      />
    </div>
  );
}

interface SlipProps {
  transaction: Transaction;
  request: RequestSummary;
  suggestion: Suggestion | null;
  position: number;
  codeInNote: boolean;
  /** Null for a dismissed transfer, which must be brought back before anyone decides. */
  choice: {
    split: boolean;
    chosen: boolean;
    amount: string;
    busy: boolean;
    onChoose: () => void;
    onAmount: (amount: string) => void;
    onReject: () => void;
  } | null;
}

export function Slip({ transaction, request, suggestion, position, codeInNote, choice }: SlipProps) {
  const { t } = useTranslation("review");
  const reasonsId = useId();
  const equal = toFils(request.remaining) === toFils(transaction.remaining);
  const amount = toFils(choice?.amount ?? "");
  const over = choice?.chosen && amount !== null ? amount - (toFils(request.remaining) ?? 0) : 0;

  const row: ReactNode = (
    <>
      <span className="flex items-center gap-1.5 self-start pt-1">
        {choice && (
          <input
            id={`slip-${request.id}`}
            type={choice.split ? "checkbox" : "radio"}
            name={`slip-${transaction.id}`}
            className="accent-carbon size-5 shrink-0"
            checked={choice.chosen}
            onChange={choice.onChoose}
            aria-describedby={reasonsId}
            // A payer added by search appears here, and the keyboard follows.
            autoFocus={suggestion === null}
          />
        )}
        {choice && position <= 5 && (
          <span aria-hidden className="hidden lg:inline">
            <KeyCap>{String(position)}</KeyCap>
          </span>
        )}
      </span>
      <span>
        <span className="block font-semibold break-words">
          <bdi>{request.payer_name}</bdi>
        </span>
        <span className="text-ink-soft block text-sm break-words">
          <bdi>{request.collection_title}</bdi>
        </span>
      </span>
      <span className={cx(MIDDLE, "flex flex-wrap items-center gap-2 self-start")}>
        <bdi dir="ltr" className={cx("rounded-sm px-1", codeInNote && MARKS.code)}>
          {request.reference}
        </bdi>
        <StatusBadge status={request.status} claimed={request.claimed_at !== null} />
      </span>
      <Amount value={request.remaining} equal={equal} label={t("due")} />
    </>
  );

  return (
    <li
      className={cx(
        "border-s-4 py-3",
        choice?.chosen ? "border-carbon bg-carbon-wash/50" : "border-transparent",
      )}
    >
      {choice ? (
        <label className={cx(COLUMNS, "cursor-pointer ps-2 pe-3")}>{row}</label>
      ) : (
        <div className={cx(COLUMNS, "ps-2 pe-3")}>{row}</div>
      )}
      <div className="mt-2 grid gap-3 ps-16 pe-3">
        <ul id={reasonsId} className="marker:text-field list-disc space-y-0.5 ps-4 text-sm">
          {suggestion ? (
            suggestion.reasons.map((reason) => (
              <li key={reason.code}>
                {t([`reasons.${reason.code}`, "reasons.unknown"], reasonValues(reason, transaction, request))}
              </li>
            ))
          ) : (
            <li>{t("reasons.added")}</li>
          )}
          {over > 0 && !suggestion && <li>{t("reasons.over", { amount: formatAmount(fromFils(over)) })}</li>}
        </ul>
        {choice?.split && choice.chosen && (
          <div className="max-w-48">
            <Field
              label={t("amountFor", { name: isolate(request.payer_name) })}
              dir="ltr"
              inputMode="decimal"
              autoComplete="off"
              className="tabular-nums"
              value={choice.amount}
              error={amount === null || amount === 0 ? t("blocker.amount") : undefined}
              onChange={(event) => choice.onAmount(event.target.value)}
            />
          </div>
        )}
        {choice && suggestion && (
          <Button
            variant="quiet"
            className="-ms-4 justify-self-start"
            busy={choice.busy}
            aria-label={t("rejectOneFor", { name: request.payer_name })}
            onClick={choice.onReject}
          >
            {t("rejectOne")}
          </Button>
        )}
      </div>
    </li>
  );
}
