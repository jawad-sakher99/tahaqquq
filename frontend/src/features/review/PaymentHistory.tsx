import { useMutation } from "@/lib/useMutation";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { Loading } from "@/components/Loading";
import { Notice } from "@/components/Notice";
import { api, ApiError } from "@/lib/api";
import { cx } from "@/lib/cx";
import { formatAmount, formatDate, formatDateTime, isolate } from "@/lib/format";
import { useOrganisation } from "@/lib/organisation";
import { organisationPath, useHistory, useRefreshOrganisation } from "./api";
import { fromFils, toFils } from "./fils";

/** The bank money given to one payment request, and the refunds recorded for it. */
export function PaymentHistory({ requestId }: { requestId: string }) {
  const { t, i18n } = useTranslation("review");
  const organisation = useOrganisation();
  const canReview = organisation.can("review");
  const refresh = useRefreshOrganisation(organisation.id);
  const history = useHistory(organisation.id, requestId);
  const [refunding, setRefunding] = useState(false);
  // The buttons below disappear when they are done, and the focus goes to the heading above them.
  const received = useRef<HTMLHeadingElement>(null);
  const refunded = useRef<HTMLHeadingElement>(null);

  const reverse = useMutation({
    // Without a connection, fail at once instead of sending it later.
    networkMode: "always",
    mutationFn: (allocationId: string) =>
      api<undefined>(`${organisationPath(organisation.id)}/allocations/${allocationId}/reverse`, {
        method: "POST",
      }),
    onSettled: () => refresh(),
  });

  if (history.isPending) return <Loading />;
  if (history.isError) return <ErrorNotice error={history.error} onRetry={() => void history.refetch()} />;

  const { allocations, refunds } = history.data;
  const sum = (amounts: string[]) => amounts.reduce((total, amount) => total + (toFils(amount) ?? 0), 0);
  const paid =
    sum(allocations.filter(({ reversed_at }) => reversed_at === null).map(({ amount }) => amount)) -
    sum(refunds.map(({ amount }) => amount));

  return (
    <div className="grid gap-6">
      <section className="grid gap-2">
        <h3 ref={received} tabIndex={-1} className="text-lg outline-none">
          {t("history.received")}
        </h3>
        {allocations.length === 0 && <p className="text-ink-soft">{t("history.none")}</p>}
        <ul className="divide-rule divide-y">
          {allocations.map(({ id, amount, source, created_at, reversed_at, booked_at, bank_reference }) => (
            <li key={id} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 py-3">
              <span className="font-medium break-words">
                {t("history.booked", { date: formatDate(booked_at, i18n.language) })}
              </span>
              <span
                dir="ltr"
                className={cx(
                  "text-end font-medium tabular-nums",
                  reversed_at && "text-ink-soft line-through",
                )}
              >
                {formatAmount(amount)}
              </span>
              <span className="text-ink-soft text-sm">
                {bank_reference && t("history.bankReference", { reference: isolate(bank_reference) })}{" "}
                {t(`history.${source}`, { date: formatDateTime(created_at, i18n.language) })}{" "}
                {reversed_at && t("history.reversed", { date: formatDateTime(reversed_at, i18n.language) })}
              </span>
              {canReview && !reversed_at && (
                <Button
                  variant="quiet"
                  busy={reverse.isPending && reverse.variables === id}
                  disabled={reverse.isPending && reverse.variables !== id}
                  aria-label={t("history.undoOne", { amount: formatAmount(amount) })}
                  onClick={() => reverse.mutate(id, { onSuccess: () => received.current?.focus() })}
                >
                  {t("undo")}
                </Button>
              )}
            </li>
          ))}
        </ul>
        <div aria-live="polite">
          {reverse.isSuccess && <p className="text-matched">{t("history.undone")}</p>}
        </div>
        {reverse.isError && <ErrorNotice error={reverse.error} namespace="review" />}
      </section>

      <section className="grid gap-2">
        <h3 ref={refunded} tabIndex={-1} className="text-lg outline-none">
          {t("history.refunds")}
        </h3>
        {refunds.length === 0 && <p className="text-ink-soft">{t("history.noRefunds")}</p>}
        <ul className="divide-rule divide-y">
          {refunds.map(({ id, amount, note, created_at }) => (
            <li key={id} className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 py-3">
              <span className="text-ink-soft text-sm">{formatDateTime(created_at, i18n.language)}</span>
              <span dir="ltr" className="font-medium tabular-nums">
                {formatAmount(amount)}
              </span>
              {note && (
                <span dir="auto" className="col-span-2 break-words">
                  {note}
                </span>
              )}
            </li>
          ))}
        </ul>
        {canReview &&
          paid > 0 &&
          (refunding ? (
            <RefundForm
              requestId={requestId}
              paid={paid}
              onClose={() => {
                setRefunding(false);
                refunded.current?.focus();
              }}
            />
          ) : (
            <Button variant="secondary" className="justify-self-start" onClick={() => setRefunding(true)}>
              {t("refund.open")}
            </Button>
          ))}
      </section>
    </div>
  );
}

function RefundForm({ requestId, paid, onClose }: { requestId: string; paid: number; onClose: () => void }) {
  const { t } = useTranslation("review");
  const organisation = useOrganisation();
  const refresh = useRefreshOrganisation(organisation.id);
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [checked, setChecked] = useState(false);
  // The server records one refund for this id, also when a lost answer makes the form send it again.
  const [refundId] = useState(() => crypto.randomUUID());

  const fils = toFils(amount);
  const problem = !fils
    ? t("blocker.amount")
    : fils > paid
      ? t("refund.tooMuch", { amount: formatAmount(fromFils(paid)) })
      : undefined;

  const record = useMutation({
    networkMode: "always",
    mutationFn: (exactAmount: string) =>
      api<unknown>(`${organisationPath(organisation.id)}/payment-requests/${requestId}/refunds`, {
        method: "POST",
        body: { id: refundId, amount: exactAmount, note: note.trim() },
      }),
    onSuccess: async () => {
      await refresh();
      onClose();
    },
    // The refund may be recorded although its answer was lost. The list above then shows it.
    onError: () => refresh(),
  });

  return (
    <form
      noValidate
      className="grid max-w-md gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        setChecked(true);
        if (!fils || problem) event.currentTarget.querySelector("input")?.focus();
        else record.mutate(fromFils(fils));
      }}
    >
      <Notice tone="warning">
        <p className="font-semibold">{t("refund.notMoving")}</p>
        <p>{t("refund.first")}</p>
      </Notice>
      <Field
        label={t("refund.amount")}
        hint={t("refund.atMost", { amount: formatAmount(fromFils(paid)) })}
        error={checked ? problem : undefined}
        dir="ltr"
        inputMode="decimal"
        autoComplete="off"
        autoFocus
        value={amount}
        onChange={(event) => setAmount(event.target.value)}
      />
      <Field
        label={t("refund.note")}
        hint={t("refund.noteHint")}
        maxLength={500}
        value={note}
        onChange={(event) => setNote(event.target.value)}
      />
      {record.isError &&
        (record.error instanceof ApiError && record.error.code === "personal_data_deleted" ? (
          <Notice tone="problem">{t("refund.noteRefused")}</Notice>
        ) : (
          <ErrorNotice error={record.error} namespace="review" />
        ))}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" busy={record.isPending}>
          {t("refund.submit")}
        </Button>
        <Button variant="quiet" onClick={onClose}>
          {t("cancel")}
        </Button>
      </div>
    </form>
  );
}
