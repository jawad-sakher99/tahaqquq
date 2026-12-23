import { useEffect, useRef, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router";
import { Button, buttonClass } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { Loading } from "@/components/Loading";
import { Notice } from "@/components/Notice";
import { PageTitle } from "@/components/PageTitle";
import { ApiError } from "@/lib/api";
import { useOrganisation } from "@/lib/organisation";
import { useErrorMessage } from "@/lib/useErrorMessage";
import { useCollection, useSaveCollection, type Collection } from "./api";
import { fromAmmanInput, toAmmanInput } from "./time";

export function NewCollectionPage() {
  const { t } = useTranslation("collections");
  const { can } = useOrganisation();
  if (!can("manage_collections")) return <Notice tone="problem">{t("common:errors.forbidden")}</Notice>;
  return <CollectionForm />;
}

export function EditCollectionPage() {
  const { collectionId = "" } = useParams();
  const { t } = useTranslation("collections");
  const { can } = useOrganisation();
  // Saving replaces every field, so the form never starts from an old copy.
  const collection = useCollection(collectionId, "always");
  if (!can("manage_collections")) return <Notice tone="problem">{t("common:errors.forbidden")}</Notice>;
  if (!collection.isFetchedAfterMount) return <Loading />;
  if (!collection.data) {
    return <ErrorNotice error={collection.error} onRetry={() => void collection.refetch()} />;
  }
  if (collection.data.personal_data_deleted_at) {
    return <Notice tone="problem">{t("errors.personal_data_deleted")}</Notice>;
  }
  return <CollectionForm key={collectionId} collection={collection.data} />;
}

interface PriceRow {
  key: string;
  id: string | null;
  label: string;
  amount: string;
}

const emptyRow = (): PriceRow => ({ key: crypto.randomUUID(), id: null, label: "", amount: "" });

/** An Arabic keyboard types ١٢٫٥ for 12.5. */
function latinAmount(value: string): string {
  return value
    .trim()
    .replace(/[٠-٩]/g, (digit) => String(digit.charCodeAt(0) - 0x0660))
    .replace("٫", ".");
}

const isAmount = (value: string) => /^\d{1,9}(\.\d{1,3})?$/.test(value) && /[1-9]/.test(value);

function CollectionForm({ collection }: { collection?: Collection }) {
  const { t } = useTranslation("collections");
  const message = useErrorMessage("collections");
  const navigate = useNavigate();
  const { id: organisationId } = useOrganisation();
  const save = useSaveCollection(collection?.id);
  const form = useRef<HTMLFormElement>(null);
  const addPrice = useRef<HTMLButtonElement>(null);

  const [title, setTitle] = useState(collection?.title ?? "");
  const [alias, setAlias] = useState(collection?.cliq_alias ?? "");
  const [opensAt, setOpensAt] = useState(toAmmanInput(collection?.opens_at ?? null));
  const [closesAt, setClosesAt] = useState(toAmmanInput(collection?.closes_at ?? null));
  const [prices, setPrices] = useState<PriceRow[]>(
    () => collection?.price_options.map((price) => ({ ...price, key: price.id })) ?? [emptyRow()],
  );
  const [errors, setErrors] = useState<Record<string, string>>({});

  const serverCode = save.error instanceof ApiError ? save.error.code : "";
  const aliasError =
    serverCode.startsWith("alias_") || serverCode === "collection_needs_alias"
      ? message(save.error)
      : undefined;
  const closesError = serverCode === "closes_before_opens" ? message(save.error) : undefined;

  useEffect(() => {
    form.current?.querySelector<HTMLElement>("[aria-invalid=true]")?.focus();
  }, [errors, save.error]);

  const listPath = `/app/${organisationId}/collections`;

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    // A row that was never filled in is not a price.
    const rows = prices
      .map((row) => ({ ...row, label: row.label.trim(), amount: latinAmount(row.amount) }))
      .filter((row) => row.id ?? (row.label || row.amount));
    const found: Record<string, string> = {};
    if (!title.trim()) found.title = t("form.titleRequired");
    for (const row of rows) {
      if (!row.label) found[`${row.key}-label`] = t("form.labelRequired");
      if (!isAmount(row.amount)) found[`${row.key}-amount`] = t("form.amountInvalid");
    }
    // The browser reports a half-typed date as empty, and saving that would silently drop it.
    for (const name of ["opensAt", "closesAt"]) {
      const input = form.current?.elements.namedItem(name);
      if (input instanceof HTMLInputElement && !input.validity.valid) found[name] = t("form.dateInvalid");
    }
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    save.mutate(
      {
        title,
        cliq_alias: alias,
        opens_at: fromAmmanInput(opensAt),
        closes_at: fromAmmanInput(closesAt),
        price_options: rows.map(({ id, label, amount }) => ({ id, label, amount })),
      },
      { onSuccess: (saved) => void navigate(`${listPath}/${saved.id}`, { replace: true }) },
    );
  }

  function changePrice(key: string, change: Partial<PriceRow>) {
    setPrices((rows) => rows.map((row) => (row.key === key ? { ...row, ...change } : row)));
  }

  return (
    <form ref={form} onSubmit={submit} noValidate className="grid max-w-2xl gap-8">
      <PageTitle>{t(collection ? "form.editTitle" : "form.newTitle")}</PageTitle>

      <div className="grid gap-5">
        <Field
          label={t("form.title")}
          hint={t("form.titleHint")}
          error={errors.title}
          value={title}
          maxLength={120}
          required
          onChange={(event) => setTitle(event.target.value)}
        />
        <Field
          label={t("alias")}
          hint={t("form.aliasHint")}
          error={aliasError}
          value={alias}
          maxLength={100}
          dir="ltr"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          onChange={(event) => setAlias(event.target.value)}
        />
      </div>

      <fieldset className="grid gap-4">
        <legend className="text-xl font-semibold">{t("prices")}</legend>
        <p className="text-ink-soft">{t(collection ? "form.pricesEditHint" : "form.pricesHint")}</p>
        {prices.map((row, index) => (
          <fieldset
            key={row.key}
            className="border-rule grid gap-3 border-b border-dashed pb-4 sm:grid-cols-[1fr_10rem_auto] sm:items-start"
          >
            <legend className="sr-only">{t("form.priceNumber", { number: index + 1 })}</legend>
            <Field
              label={t("form.label")}
              error={errors[`${row.key}-label`]}
              value={row.label}
              maxLength={80}
              onChange={(event) => changePrice(row.key, { label: event.target.value })}
            />
            <Field
              label={t("form.amount")}
              error={errors[`${row.key}-amount`]}
              value={row.amount}
              dir="ltr"
              inputMode="decimal"
              autoComplete="off"
              onChange={(event) => changePrice(row.key, { amount: event.target.value })}
            />
            <Button
              variant="quiet"
              className="justify-self-start sm:mt-7.5"
              aria-label={t("form.removePriceNumber", { number: index + 1 })}
              onClick={() => {
                setPrices((rows) => rows.filter((other) => other.key !== row.key));
                addPrice.current?.focus(); // The pressed button disappears with its row.
              }}
            >
              {t("form.removePrice")}
            </Button>
          </fieldset>
        ))}
        <Button
          ref={addPrice}
          variant="secondary"
          className="justify-self-start"
          disabled={prices.length >= 50}
          onClick={() => setPrices((rows) => [...rows, emptyRow()])}
        >
          {t("form.addPrice")}
        </Button>
      </fieldset>

      <fieldset className="grid gap-4">
        <legend className="text-xl font-semibold">{t("form.dates")}</legend>
        <p className="text-ink-soft">{t("form.datesHint")}</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label={t("opensAt")}
            error={errors.opensAt}
            name="opensAt"
            type="datetime-local"
            min="2000-01-02T00:00"
            max="2099-12-31T23:59"
            value={opensAt}
            onChange={(event) => setOpensAt(event.target.value)}
          />
          <Field
            label={t("closesAt")}
            error={errors.closesAt ?? closesError}
            name="closesAt"
            type="datetime-local"
            min="2000-01-02T00:00"
            max="2099-12-31T23:59"
            value={closesAt}
            onChange={(event) => setClosesAt(event.target.value)}
          />
        </div>
      </fieldset>

      {save.isError && !aliasError && !closesError && (
        <ErrorNotice error={save.error} namespace="collections" />
      )}
      <div className="flex flex-wrap gap-3">
        <Button type="submit" busy={save.isPending}>
          {t(collection ? "form.save" : "form.create")}
        </Button>
        <Link
          to={collection ? `${listPath}/${collection.id}` : listPath}
          className={buttonClass("secondary")}
        >
          {t("cancel")}
        </Link>
      </div>
    </form>
  );
}
