import { useId, useRef, useState, type SyntheticEvent } from "react";
import { flushSync } from "react-dom";
import { useTranslation } from "react-i18next";
import { Amount } from "@/components/Amount";
import { Button } from "@/components/Button";
import { ConfirmDialog } from "@/components/Dialog";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { StatusBadge } from "@/components/StatusBadge";
import { PaymentHistory } from "@/features/review/PaymentHistory";
import { useOrganisation } from "@/lib/organisation";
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
  const close = () => {
    // The panel is gone before the focus moves, because a dialog inside it would not let the focus out.
    flushSync(() => setOpen(false));
    toggle.current?.focus();
  };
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
        <div className="text-end">
          <p>
            <span className="sr-only">{t("fields.due")}: </span>
            <Amount value={payer.amount_due} currency />
          </p>
          {payer.status !== "paid" && payer.paid !== "0.000" && (
            <p className="text-ink-soft text-sm">
              {t("paid")} <Amount value={payer.paid} />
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
              <EditForm payer={payer} onSaved={close} />
              <ReplaceLink payer={payer} />
              <CancelRequest payer={payer} onCancelled={close} />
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
      {edit.isError && <ErrorNotice error={edit.error} namespace="payers" />}
      <Button type="submit" className="justify-self-start" busy={edit.isPending}>
        {t("edit.submit")}
      </Button>
    </form>
  );
}

function ReplaceLink({ payer }: { payer: Payer }) {
  const { t } = useTranslation("payers");
  const replace = useReplaceLink(payer.id);
  if (replace.data) return <CopyLink url={replace.data.page_url} />;
  return (
    <div className="grid justify-items-start gap-2">
      <p className="max-w-prose">{t("newLink.note")}</p>
      {replace.isError && <ErrorNotice error={replace.error} namespace="payers" />}
      <Button variant="secondary" busy={replace.isPending} onClick={() => replace.mutate(undefined)}>
        {t("newLink.submit")}
      </Button>
    </div>
  );
}

function CancelRequest({ payer, onCancelled }: { payer: Payer; onCancelled: () => void }) {
  const { t } = useTranslation("payers");
  const cancel = useCancelPayer(payer.id);
  const [asking, setAsking] = useState(false);
  return (
    <>
      <Button
        variant="danger"
        className="justify-self-start"
        onClick={() => {
          cancel.reset();
          setAsking(true);
        }}
      >
        {t("cancel.submit")}
      </Button>
      {asking && (
        <ConfirmDialog
          namespace="payers"
          title={t("cancel.title")}
          action={t("cancel.submit")}
          busy={cancel.isPending}
          error={cancel.error}
          onConfirm={() => cancel.mutate(undefined, { onSuccess: onCancelled })}
          onClose={() => setAsking(false)}
        >
          <p className="font-medium wrap-anywhere">
            <bdi>{payer.payer_name}</bdi>
          </p>
          <p>{t("cancel.note")}</p>
        </ConfirmDialog>
      )}
    </>
  );
}
