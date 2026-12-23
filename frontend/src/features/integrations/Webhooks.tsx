import { useRef, useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ConfirmDialog } from "@/components/Dialog";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { Loading } from "@/components/Loading";
import { Notice } from "@/components/Notice";
import { Stamp } from "@/components/Stamp";
import { useErrorMessage } from "@/lib/useErrorMessage";
import {
  useCreateWebhook,
  useDeleteWebhook,
  useSendTest,
  useUpdateWebhook,
  useWebhooks,
  type Webhook,
} from "./api";
import { SecretOnce } from "./SecretOnce";

export function Webhooks() {
  const { t } = useTranslation("integrations");
  const webhooks = useWebhooks();
  const create = useCreateWebhook();
  return (
    <section aria-labelledby="webhooks" className="grid gap-5">
      <div className="grid gap-1">
        <h2 id="webhooks" className="text-xl">
          {t("webhooks.title")}
        </h2>
        <p className="text-ink-soft max-w-prose">{t("webhooks.intro")}</p>
      </div>
      {create.data ? (
        <SecretOnce label={t("webhooks.secret")} value={create.data.secret} onDone={() => create.reset()} />
      ) : (
        <AddressForm
          action={t("webhooks.create")}
          busy={create.isPending}
          error={create.error}
          onSave={(url) => create.mutate(url)}
        />
      )}
      {webhooks.isPending && <Loading />}
      {webhooks.isError && <ErrorNotice error={webhooks.error} onRetry={() => void webhooks.refetch()} />}
      {webhooks.data?.length === 0 && <p className="text-ink-soft">{t("webhooks.empty")}</p>}
      {webhooks.data && webhooks.data.length > 0 && (
        <ul className="border-rule bg-surface divide-rule divide-y rounded-md border">
          {webhooks.data.map((webhook) => (
            <WebhookRow key={webhook.id} webhook={webhook} />
          ))}
        </ul>
      )}
    </section>
  );
}

interface AddressFormProps {
  initial?: string;
  action: string;
  busy: boolean;
  error: Error | null;
  onSave: (url: string) => void;
}

function AddressForm({ initial = "", action, busy, error, onSave }: AddressFormProps) {
  const { t } = useTranslation("integrations");
  const message = useErrorMessage("integrations");
  const [url, setUrl] = useState(initial);

  function handleSubmit(event: SubmitEvent) {
    event.preventDefault();
    onSave(url.trim());
  }

  return (
    <form onSubmit={handleSubmit} className="grid w-full max-w-xl gap-4">
      <Field
        label={t("webhooks.address")}
        hint={t("webhooks.addressHint")}
        error={error ? message(error) : undefined}
        type="url"
        dir="ltr"
        placeholder="https://example.com/tahaqquq"
        value={url}
        onChange={(event) => setUrl(event.target.value)}
        maxLength={2000}
        required
        autoComplete="off"
      />
      <Button type="submit" className="justify-self-start" busy={busy} disabled={!url.trim()}>
        {action}
      </Button>
    </form>
  );
}

function WebhookRow({ webhook }: { webhook: Webhook }) {
  const { t } = useTranslation("integrations");
  const update = useUpdateWebhook();
  const test = useSendTest();
  const remove = useDeleteWebhook();
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const editButton = useRef<HTMLButtonElement>(null);
  const failed = test.error ?? (editing ? null : update.error);

  return (
    <li className="grid gap-3 px-4 py-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <bdi dir="ltr" className="min-w-0 font-semibold break-all">
          {webhook.url}
        </bdi>
        <Stamp ink={webhook.enabled ? "matched" : "neutral"}>
          {t(webhook.enabled ? "webhooks.on" : "webhooks.off")}
        </Stamp>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="secondary"
          busy={test.isPending}
          disabled={!webhook.enabled}
          onClick={() => test.mutate(webhook.id)}
        >
          {t("webhooks.test")}
          <span className="sr-only"> {webhook.url}</span>
        </Button>
        <Button
          variant="quiet"
          busy={update.isPending}
          onClick={() => update.mutate({ id: webhook.id, enabled: !webhook.enabled })}
        >
          {t(webhook.enabled ? "webhooks.turnOff" : "webhooks.turnOn")}
          <span className="sr-only"> {webhook.url}</span>
        </Button>
        <Button
          ref={editButton}
          variant="quiet"
          aria-expanded={editing}
          onClick={() => {
            update.reset();
            setEditing(!editing);
          }}
        >
          {t(editing ? "cancel" : "webhooks.edit")}
          <span className="sr-only"> {webhook.url}</span>
        </Button>
        <Button
          variant="danger"
          onClick={() => {
            remove.reset();
            setDeleting(true);
          }}
        >
          {t("webhooks.delete")}
          <span className="sr-only"> {webhook.url}</span>
        </Button>
      </div>
      {editing && (
        <AddressForm
          initial={webhook.url}
          action={t("webhooks.save")}
          busy={update.isPending}
          error={update.error}
          onSave={(url) =>
            update.mutate(
              { id: webhook.id, url },
              {
                onSuccess: () => {
                  setEditing(false);
                  editButton.current?.focus(); // The form that had the focus is gone.
                },
              },
            )
          }
        />
      )}
      {test.isSuccess && <Notice>{t("webhooks.testSent")}</Notice>}
      {failed && <ErrorNotice error={failed} namespace="integrations" />}
      {deleting && (
        <ConfirmDialog
          namespace="integrations"
          title={t("webhooks.deleteTitle")}
          action={t("webhooks.delete")}
          busy={remove.isPending}
          error={remove.error}
          onConfirm={() => remove.mutate(webhook.id)}
          onClose={() => setDeleting(false)}
        >
          <p className="font-medium break-all">
            <bdi dir="ltr">{webhook.url}</bdi>
          </p>
          <p>{t("webhooks.deleteQuestion")}</p>
        </ConfirmDialog>
      )}
    </li>
  );
}
