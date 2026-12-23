import { useEffect, useRef, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";
import { Amount } from "@/components/Amount";
import { Button } from "@/components/Button";
import { CodeCells } from "@/components/CodeCells";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field, INPUT_CLASS } from "@/components/Field";
import { formatAmount, isolate } from "@/lib/format";
import { refusedFields, useAddPayer, type CreatedPayer, type PriceOption } from "./api";
import { CopyLink } from "./CopyLink";
import { textOf } from "./form";

const OTHER = "other";

export function AddPayer({
  collectionId,
  prices,
  onClose,
}: {
  collectionId: string;
  prices: PriceOption[];
  onClose: () => void;
}) {
  const { t } = useTranslation("payers");
  const add = useAddPayer(collectionId);
  const only = prices.length === 1 ? prices[0] : undefined;
  const [price, setPrice] = useState(prices.length === 0 ? OTHER : (only?.id ?? ""));
  const refused = refusedFields(add.error);
  const errorOf = (field: string) => (refused.includes(field) ? t(`invalid.${field}`) : undefined);

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    add.mutate({
      payer_name: textOf(form, "payer_name") ?? "",
      phone: textOf(form, "phone"),
      email: textOf(form, "email"),
      amount_due: price === OTHER ? textOf(form, "amount_due") : null,
      price_option_id: price === OTHER ? null : price,
    });
  }

  if (add.data) return <Added payer={add.data} onAnother={() => add.reset()} onClose={onClose} />;

  return (
    <form onSubmit={submit} className="grid gap-4">
      <h3 className="text-lg">{t("add.title")}</h3>
      <div className="grid items-start gap-4 sm:grid-cols-2">
        <Field
          label={t("fields.name")}
          name="payer_name"
          dir="auto"
          required
          autoFocus
          maxLength={200}
          autoComplete="off"
          error={errorOf("payer_name")}
        />
        <Field
          label={t("fields.phone")}
          hint={t("fields.optional")}
          name="phone"
          type="tel"
          dir="ltr"
          autoComplete="off"
          error={errorOf("phone")}
        />
        <Field
          label={t("fields.email")}
          hint={t("fields.optional")}
          name="email"
          type="email"
          dir="ltr"
          autoComplete="off"
          error={errorOf("email")}
        />
        {prices.length > 0 && (
          <label className="grid gap-1.5 font-medium">
            {t("fields.price")}
            <select
              required
              value={price}
              onChange={(event) => setPrice(event.target.value)}
              className={INPUT_CLASS}
            >
              {!only && <option value="">{t("add.choosePrice")}</option>}
              {prices.map((option) => (
                <option key={option.id} value={option.id}>
                  {t("add.priceOption", {
                    label: isolate(option.label),
                    amount: formatAmount(option.amount),
                  })}
                </option>
              ))}
              <option value={OTHER}>{t("add.otherAmount")}</option>
            </select>
          </label>
        )}
        {price === OTHER && (
          <Field
            label={t("fields.amount")}
            name="amount_due"
            dir="ltr"
            inputMode="decimal"
            required
            autoComplete="off"
            error={errorOf("amount_due")}
          />
        )}
      </div>
      {add.isError && <ErrorNotice error={add.error} namespace="payers" />}
      <div className="flex flex-wrap gap-3">
        <Button type="submit" busy={add.isPending}>
          {t("add.submit")}
        </Button>
        <Button variant="quiet" onClick={onClose}>
          {t("close")}
        </Button>
      </div>
    </form>
  );
}

function Added({
  payer,
  onAnother,
  onClose,
}: {
  payer: CreatedPayer;
  onAnother: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation("payers");
  const heading = useRef<HTMLHeadingElement>(null);
  // The form that had the focus is gone.
  useEffect(() => heading.current?.focus(), []);
  return (
    <div className="grid gap-4">
      <h3 ref={heading} tabIndex={-1} className="text-matched text-lg break-words outline-none">
        {t("added.title", { name: isolate(payer.payer_name) })}
      </h3>
      <div className="grid justify-items-start gap-2">
        <p className="text-ink-soft text-sm">{t("added.code")}</p>
        <CodeCells code={payer.reference} />
        <p>
          {t("fields.due")}: <Amount value={payer.amount_due} currency />
        </p>
      </div>
      <CopyLink url={payer.page_url} />
      <div className="flex flex-wrap gap-3">
        <Button onClick={onAnother}>{t("added.another")}</Button>
        <Button variant="quiet" onClick={onClose}>
          {t("close")}
        </Button>
      </div>
    </div>
  );
}
