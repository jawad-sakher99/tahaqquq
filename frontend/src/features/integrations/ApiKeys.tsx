import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ConfirmDialog } from "@/components/Dialog";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { Loading } from "@/components/Loading";
import { formatDate, formatDateTime } from "@/lib/format";
import {
  SCOPE_LABELS,
  SCOPES,
  useApiKeys,
  useCreateApiKey,
  useRevokeApiKey,
  type ApiKey,
  type Scope,
} from "./api";
import { SecretOnce } from "./SecretOnce";

export function ApiKeys() {
  const { t } = useTranslation("integrations");
  const keys = useApiKeys();
  return (
    <section aria-labelledby="api-keys" className="grid gap-5">
      <div className="grid gap-1">
        <h2 id="api-keys" className="text-xl">
          {t("keys.title")}
        </h2>
        <p className="text-ink-soft max-w-prose">{t("keys.intro")}</p>
      </div>
      <NewKey />
      {keys.isPending && <Loading />}
      {keys.isError && <ErrorNotice error={keys.error} onRetry={() => void keys.refetch()} />}
      {keys.data?.length === 0 && <p className="text-ink-soft">{t("keys.empty")}</p>}
      {keys.data && keys.data.length > 0 && (
        <ul className="border-rule bg-surface divide-rule divide-y rounded-md border">
          {keys.data.map((key) => (
            <KeyRow key={key.id} apiKey={key} />
          ))}
        </ul>
      )}
    </section>
  );
}

function NewKey() {
  const { t } = useTranslation("integrations");
  const create = useCreateApiKey();
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<readonly Scope[]>(SCOPES);

  if (create.data) {
    return <SecretOnce label={t("keys.secret")} value={create.data.secret} onDone={() => create.reset()} />;
  }

  function handleSubmit(event: SubmitEvent) {
    event.preventDefault();
    create.mutate({ name: name.trim(), scopes: [...scopes] }, { onSuccess: () => setName("") });
  }

  return (
    <form onSubmit={handleSubmit} className="grid max-w-xl gap-4">
      <Field
        label={t("keys.name")}
        hint={t("keys.nameHint")}
        value={name}
        onChange={(event) => setName(event.target.value)}
        maxLength={80}
        required
        autoComplete="off"
      />
      <fieldset className="grid gap-1">
        <legend className="font-medium">{t("keys.allowed")}</legend>
        {SCOPES.map((scope) => (
          <label key={scope} className="flex min-h-11 items-center gap-3">
            <input
              type="checkbox"
              className="accent-carbon size-5 shrink-0"
              checked={scopes.includes(scope)}
              onChange={(event) =>
                setScopes(
                  SCOPES.filter((known) => (known === scope ? event.target.checked : scopes.includes(known))),
                )
              }
            />
            {t(SCOPE_LABELS[scope])}
          </label>
        ))}
      </fieldset>
      {create.isError && <ErrorNotice error={create.error} namespace="integrations" />}
      <Button
        type="submit"
        className="justify-self-start"
        busy={create.isPending}
        disabled={!name.trim() || scopes.length === 0}
      >
        {t("keys.create")}
      </Button>
    </form>
  );
}

function KeyRow({ apiKey }: { apiKey: ApiKey }) {
  const { t, i18n } = useTranslation("integrations");
  const revoke = useRevokeApiKey();
  const [asking, setAsking] = useState(false);
  return (
    <li className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-4">
      <div className="grid min-w-0 gap-1">
        <p className="flex flex-wrap items-baseline gap-x-3">
          <bdi className="font-semibold break-words">{apiKey.name}</bdi>
          <bdi dir="ltr" className="text-ink-soft text-sm">
            tq_{apiKey.prefix}_…
          </bdi>
        </p>
        <p className="text-sm">
          {apiKey.scopes.map((scope) => t(SCOPE_LABELS[scope])).join(t("listSeparator"))}
        </p>
        <p className="text-ink-soft text-sm">
          {t("keys.created", { date: formatDate(apiKey.created_at, i18n.language) })}{" "}
          {apiKey.last_used_at
            ? t("keys.lastUsed", { date: formatDateTime(apiKey.last_used_at, i18n.language) })
            : t("keys.neverUsed")}
        </p>
      </div>
      {apiKey.revoked_at ? (
        <p className="text-problem text-sm">
          {t("keys.revoked", { date: formatDate(apiKey.revoked_at, i18n.language) })}
        </p>
      ) : (
        <Button
          variant="danger"
          onClick={() => {
            revoke.reset();
            setAsking(true);
          }}
        >
          {t("keys.revoke")}
          <span className="sr-only"> {apiKey.name}</span>
        </Button>
      )}
      {asking && (
        <ConfirmDialog
          namespace="integrations"
          title={t("keys.revokeTitle")}
          action={t("keys.revoke")}
          busy={revoke.isPending}
          error={revoke.error}
          onConfirm={() => revoke.mutate(apiKey.id, { onSuccess: () => setAsking(false) })}
          onClose={() => setAsking(false)}
        >
          <p className="font-medium wrap-anywhere">
            <bdi>{apiKey.name}</bdi>
          </p>
          <p>{t("keys.revokeQuestion")}</p>
        </ConfirmDialog>
      )}
    </li>
  );
}
