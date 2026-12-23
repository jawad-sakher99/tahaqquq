import { useRef, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { CodeCells } from "@/components/CodeCells";
import { CopyButton } from "@/components/CopyButton";
import { Notice } from "@/components/Notice";
import { formatAmount, formatDateTime } from "@/lib/format";
import { useErrorMessage } from "@/lib/useErrorMessage";
import { isFinished, paymentState, useClaim, type Payment, type PaymentState } from "./usePayment";

const TONES: Record<PaymentState, "info" | "success" | "warning" | "problem"> = {
  unpaid: "info",
  claimed: "warning",
  partial: "warning",
  closed: "warning",
  paid: "success",
  overpaid: "success",
  refunded: "info",
  cancelled: "problem",
};

/** Keeps a Latin name in one piece inside an Arabic sentence, and the other way round. */
function isolate(text: string) {
  return `\u2068${text}\u2069`;
}

export function PaymentSlip({ payment, token }: { payment: Payment; token: string }) {
  const { t, i18n } = useTranslation("payer-page");
  const message = useErrorMessage("payer-page");
  const claim = useClaim(token);
  const status = useRef<HTMLDivElement>(null);

  const state = paymentState(payment);
  const finished = isFinished(payment);
  const words = {
    name: isolate(payment.payer_first_name),
    organisation: isolate(payment.organisation_name),
    due: formatAmount(payment.amount_due),
    paid: formatAmount(payment.paid),
    remaining: formatAmount(payment.remaining),
    time: payment.claimed_at ? formatDateTime(payment.claimed_at, i18n.language) : "",
  };

  function sendClaim() {
    // The button disappears, so the focus moves to the text that replaces it.
    claim.mutate(undefined, { onSuccess: () => status.current?.focus() });
  }

  return (
    <>
      <header className="grid gap-1">
        <h1 className="text-2xl wrap-anywhere">
          <bdi>{payment.collection_title}</bdi>
        </h1>
        <p className="text-ink-soft wrap-anywhere">{t("intro", words)}</p>
      </header>

      <article className="border-rule border-t-carbon bg-surface rounded-sm border border-t-4">
        <div className="grid gap-5 p-4">
          <div ref={status} tabIndex={-1} className="wrap-anywhere outline-none">
            <Notice tone={TONES[state]}>
              <p className="font-semibold">{t(`state.${state}.title`, words)}</p>
              <p className="text-sm">{t(`state.${state}.body`, words)}</p>
            </Notice>
          </div>

          {finished || !payment.is_open || payment.status === "partial" ? (
            <Summary payment={payment} />
          ) : null}

          {!finished && payment.is_open && state !== "claimed" && <Steps payment={payment} />}
          {payment.is_open && state === "claimed" && (
            // Folded away, so nobody reads the steps as a request to pay a second time.
            <details>
              <summary className="text-carbon min-h-11 cursor-pointer content-center font-medium">
                {t("showDetails")}
              </summary>
              <div className="pt-3">
                <Steps payment={payment} />
              </div>
            </details>
          )}
        </div>

        {!finished && (
          <div className="border-rule grid gap-3 border-t-2 border-dashed p-4">
            <p className="text-sm wrap-anywhere">{t("rule", words)}</p>
            {claim.isError && (
              <Notice tone="problem">
                <p>{message(claim.error)}</p>
              </Notice>
            )}
            {!payment.claimed_at && (
              <>
                <p className="text-ink-soft text-sm wrap-anywhere">{t("claimHint", words)}</p>
                <Button busy={claim.isPending} onClick={sendClaim}>
                  {t("claim")}
                </Button>
              </>
            )}
          </div>
        )}
      </article>
    </>
  );
}

function Amount({ value }: { value: string }) {
  const { t } = useTranslation("payer-page");
  return (
    <>
      <span dir="ltr" className="tabular-nums">
        {formatAmount(value)}
      </span>{" "}
      {t("currency")}
    </>
  );
}

function Summary({ payment }: { payment: Payment }) {
  const { t } = useTranslation("payer-page");
  const payable = payment.is_open && !isFinished(payment);
  return (
    <dl className="grid gap-3">
      <div className="flex justify-between gap-4">
        <dt className="text-ink-soft">{t("summary.due")}</dt>
        <dd className="font-medium">
          <Amount value={payment.amount_due} />
        </dd>
      </div>
      <div className="flex justify-between gap-4">
        <dt className="text-ink-soft">{t("summary.paid")}</dt>
        <dd className="font-medium">
          <Amount value={payment.paid} />
        </dd>
      </div>
      {/* While paying is possible, the code is in the steps. */}
      {!payable && (
        <div className="grid gap-2">
          <dt className="text-ink-soft">{t("summary.code")}</dt>
          <dd>
            <CodeCells code={payment.reference} />
          </dd>
        </div>
      )}
    </dl>
  );
}

function Steps({ payment }: { payment: Payment }) {
  const { t } = useTranslation("payer-page");
  return (
    <section className="grid gap-4">
      <h2 className="text-lg">{t("steps.title")}</h2>
      <ol className="marker:text-carbon grid list-inside list-decimal gap-6 marker:font-semibold">
        <li>{t("steps.open")}</li>
        <li>
          {t("steps.send")}
          <SlipField label={t("field.amount")} what={t("copy.amount")} value={payment.remaining}>
            <span className="text-3xl font-semibold">
              <Amount value={payment.remaining} />
            </span>
          </SlipField>
          <SlipField label={t("field.alias")} what={t("copy.alias")} value={payment.cliq_alias}>
            <bdi dir="ltr" className="text-xl font-semibold wrap-anywhere">
              {payment.cliq_alias}
            </bdi>
          </SlipField>
        </li>
        <li>
          {t("steps.note")}
          <SlipField label={t("field.code")} what={t("copy.code")} value={payment.reference}>
            <CodeCells code={payment.reference} />
          </SlipField>
          <p className="text-ink-soft mt-2 text-sm">{t("steps.why")}</p>
        </li>
      </ol>
    </section>
  );
}

/** The label and the button share a line, so the code gets the full width of a small phone. */
function SlipField({
  label,
  what,
  value,
  children,
}: {
  label: string;
  what: string;
  value: string;
  children: ReactNode;
}) {
  return (
    <div className="mt-3 grid gap-1">
      <div className="flex items-center justify-between gap-3">
        <span className="text-ink-soft text-sm">{label}</span>
        <CopyButton value={value} what={what} />
      </div>
      <div>{children}</div>
    </div>
  );
}
