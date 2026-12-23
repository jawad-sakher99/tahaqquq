import { useId, useRef, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { Notice } from "@/components/Notice";
import { StatusBadge } from "@/components/StatusBadge";
import { PaymentHistory } from "@/features/review/PaymentHistory";
import { formatAmount } from "@/lib/format";
import { useOrganisation } from "@/lib/organisation";
import { useErrorMessage } from "@/lib/useErrorMessage";
import {
  refusedFields,
  useCancelPayer,
  useEditPayer,
  useReplaceLink,
  type Payer,
  type PayerChanges,
} from "./api";
import { CopyLink } from "./CopyLink";
import { textOf } from "./form";

export function PayerRow({ payer, canManage }: { payer: Payer; canManage: boolean }) {
  const { t } = useTranslation("payers");
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const toggle = useRef<HTMLButtonElement>(null);
  const manageable = canManage && payer.status !== "cancelled";

  return (
    <li className="grid gap-4 p-4">
      <div className="grid grid-cols-2 items-start gap-x-4 gap-y-2 md:grid-cols-[minmax(0,1fr)_7rem_9rem_9rem_6rem]">
        <div className="col-span-2 min-w-0 md:col-span-1">
          <p className="font-medium break-words">
            <bdi>{payer.payer_name}</bdi>
          </p>
          <p className="text-ink-soft flex flex-wrap gap-x-4 text-sm">
            {payer.phone && <bdi dir="ltr">{payer.phone}</bdi>}
            {payer.email && (
              <bdi dir="ltr" className="min-w-0 break-all">
                {payer.email}
              </bdi>
            )}
          </p>
        </div>
        <p>
          <span className="sr-only">{t("fields.code")}: </span>
          <bdi dir="ltr" className="text-carbon font-medium tabular-nums">
            {payer.reference}
          </bdi>
        </p>
        <div className="text-end tabular-nums">
          <p>
            <span className="sr-only">{t("fields.due")}: </span>
            <bdi dir="ltr">{formatAmount(payer.amount_due)}</bdi> {t("currency")}
          </p>
          {payer.status !== "paid" && payer.paid !== "0.000" && (
            <p className="text-ink-soft text-sm">
              {t("paid")} <bdi dir="ltr">{formatAmount(payer.paid)}</bdi>
            </p>
          )}
        </div>
        <div className="self-center md:self-start">
          <StatusBadge status={payer.status} claimed={payer.claimed_at !== null} />
        </div>
        <Button
          ref={toggle}
          variant="quiet"
          className="justify-self-end md:-my-2"
          aria-expanded={open}
          aria-controls={panelId}
          aria-label={t(open ? "closeName" : manageable ? "manageName" : "historyName", {
            name: payer.payer_name,
          })}
          onClick={() => setOpen(!open)}
        >
          {t(open ? "close" : manageable ? "manage" : "history")}
        </Button>
      </div>
      {open && (
        <div id={panelId} className="border-rule grid gap-6 border-t border-dashed pt-4">
          <PaymentHistory requestId={payer.id} />
          {manageable && (
            <>
              <EditForm
                payer={payer}
                onSaved={() => {
                  setOpen(false);
                  toggle.current?.focus(); // The form that had the focus is gone.
                }}
              />
              <ReplaceLink payer={payer} />
              <CancelRequest payer={payer} />
            </>
          )}
        </div>
      )}
    </li>
  );
}

function EditForm({ payer, onSaved }: { payer: Payer; onSaved: () => void }) {
  const { t } = useTranslation("payers");
  const { can } = useOrganisation();
  const message = useErrorMessage("payers");
  const edit = useEditPayer(payer.id);
  const refused = refusedFields(edit.error);
  const errorOf = (field: string) => (refused.includes(field) ? t(`invalid.${field}`) : undefined);
  // Without this permission the values are masked, and saving them would overwrite the real ones.
  const editsContacts = can("view_contacts");

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const changes: PayerChanges = {
      payer_name: textOf(form, "payer_name") ?? "",
      amount_due: textOf(form, "amount_due") ?? "",
    };
    if (editsContacts) {
      changes.phone = textOf(form, "phone");
      changes.email = textOf(form, "email");
    }
    edit.mutate(changes, { onSuccess: onSaved });
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <div className="grid items-start gap-4 sm:grid-cols-2">
        <Field
          label={t("fields.name")}
          name="payer_name"
          dir="auto"
          required
          maxLength={200}
          autoComplete="off"
          defaultValue={payer.payer_name}
          error={errorOf("payer_name")}
        />
        <Field
          label={t("fields.amount")}
          name="amount_due"
          dir="ltr"
          inputMode="decimal"
          required
          autoComplete="off"
          defaultValue={payer.amount_due}
          hint={payer.paid === "0.000" ? undefined : t("edit.amountHint")}
          error={errorOf("amount_due")}
        />
        {editsContacts && (
          <>
            <Field
              label={t("fields.phone")}
              hint={t("fields.optional")}
              name="phone"
              type="tel"
              dir="ltr"
              autoComplete="off"
              defaultValue={payer.phone ?? ""}
              error={errorOf("phone")}
            />
            <Field
              label={t("fields.email")}
              hint={t("fields.optional")}
              name="email"
              type="email"
              dir="ltr"
              autoComplete="off"
              defaultValue={payer.email ?? ""}
              error={errorOf("email")}
            />
          </>
        )}
      </div>
      {edit.isError && <Notice tone="problem">{message(edit.error)}</Notice>}
      <Button type="submit" className="justify-self-start" busy={edit.isPending}>
        {t("edit.submit")}
      </Button>
    </form>
  );
}

function ReplaceLink({ payer }: { payer: Payer }) {
  const { t } = useTranslation("payers");
  const message = useErrorMessage("payers");
  const replace = useReplaceLink(payer.id);
  if (replace.data) return <CopyLink url={replace.data.page_url} />;
  return (
    <div className="grid justify-items-start gap-2">
      <p className="max-w-prose">{t("newLink.note")}</p>
      {replace.isError && <Notice tone="problem">{message(replace.error)}</Notice>}
      <Button variant="secondary" busy={replace.isPending} onClick={() => replace.mutate(undefined)}>
        {t("newLink.submit")}
      </Button>
    </div>
  );
}

function CancelRequest({ payer }: { payer: Payer }) {
  const { t } = useTranslation("payers");
  const message = useErrorMessage("payers");
  const cancel = useCancelPayer(payer.id);
  return (
    <details>
      <summary className="text-problem flex min-h-11 w-fit cursor-pointer items-center font-medium underline">
        {t("cancel.open")}
      </summary>
      <div className="grid justify-items-start gap-3 pt-2">
        <p className="max-w-prose">{t("cancel.note")}</p>
        {cancel.isError && <Notice tone="problem">{message(cancel.error)}</Notice>}
        <Button variant="danger" busy={cancel.isPending} onClick={() => cancel.mutate(undefined)}>
          {t("cancel.submit")}
        </Button>
      </div>
    </details>
  );
}
