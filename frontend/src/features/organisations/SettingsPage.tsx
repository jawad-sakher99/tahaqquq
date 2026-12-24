import { useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useId, useState, type ReactNode, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ConfirmDialog } from "@/components/Dialog";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { Notice } from "@/components/Notice";
import { PageTitle } from "@/components/PageTitle";
import { api } from "@/lib/api";
import { isolate } from "@/lib/format";
import { MY_ORGANISATIONS_KEY, useOrganisation } from "@/lib/organisation";
import { Invitations } from "./Invitations";
import { Members } from "./Members";

export function SettingsPage() {
  const { t } = useTranslation("organisations");
  const organisation = useOrganisation();
  return (
    // The key starts the forms again with the other organisation's values after a switch.
    <div key={organisation.id} className="grid gap-8">
      <PageTitle>{t("settings.title")}</PageTitle>
      <Section title={t("details.title")}>
        {organisation.can("manage_organisation") ? <DetailsForm /> : <Details />}
      </Section>
      <Section title={t("members.title")}>
        <Members />
      </Section>
      {organisation.can("manage_members") && (
        <Section title={t("invitations.title")}>
          <Invitations />
        </Section>
      )}
      <Section title={t("leave.title")}>
        <Leave />
      </Section>
      {organisation.can("manage_organisation") && (
        <Section title={t("delete.title")}>
          <Delete />
        </Section>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      className="border-rule grid gap-4 border-t pt-6 xl:grid-cols-[14rem_minmax(0,1fr)] xl:gap-8"
    >
      <h2 id={id} className="text-xl">
        {title}
      </h2>
      <div className="grid max-w-2xl content-start justify-items-start gap-4 *:max-w-full">{children}</div>
    </section>
  );
}

function Details() {
  const { t } = useTranslation("organisations");
  const { name, autoConfirm } = useOrganisation();
  return (
    <>
      <p className="font-medium break-words">
        <bdi>{name}</bdi>
      </p>
      <p>{t(autoConfirm ? "details.autoConfirmOn" : "details.autoConfirmOff")}</p>
    </>
  );
}

function DetailsForm() {
  const { t } = useTranslation("organisations");
  const organisation = useOrganisation();
  const queryClient = useQueryClient();
  const hintId = useId();
  const [name, setName] = useState(organisation.name);
  const [autoConfirm, setAutoConfirm] = useState(organisation.autoConfirm);
  const save = useMutation({
    // Only what this person changed, so an old tab cannot switch automatic confirmation back on.
    mutationFn: () =>
      api(`/organisations/${organisation.id}`, {
        method: "PATCH",
        body: {
          ...(name !== organisation.name && { name }),
          ...(autoConfirm !== organisation.autoConfirm && { auto_confirm: autoConfirm }),
        },
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: MY_ORGANISATIONS_KEY }),
  });
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    save.mutate();
  };
  return (
    <form onSubmit={submit} onChange={() => save.reset()} className="grid w-full gap-5">
      <Field
        label={t("fields.name")}
        value={name}
        onChange={(event) => setName(event.target.value)}
        maxLength={100}
        pattern=".*\S.*"
        required
      />
      <div className="grid gap-1">
        <label className="flex min-h-11 items-center gap-3 font-medium">
          <input
            type="checkbox"
            checked={autoConfirm}
            onChange={(event) => setAutoConfirm(event.target.checked)}
            aria-describedby={hintId}
            className="accent-carbon size-5 shrink-0"
          />
          {t("details.autoConfirm")}
        </label>
        <p id={hintId} className="text-ink-soft ps-8 text-sm">
          {t("details.autoConfirmHint")}
        </p>
      </div>
      {save.isError && <ErrorNotice error={save.error} namespace="organisations" />}
      {save.isSuccess && <Notice tone="success">{t("details.saved")}</Notice>}
      <Button type="submit" busy={save.isPending} className="justify-self-start">
        {t("details.save")}
      </Button>
    </form>
  );
}

/** After leaving or deleting. A full page load also drops the organisation's data from memory. */
function openMyOrganisations() {
  location.assign("/app");
}

function Leave() {
  const { t } = useTranslation("organisations");
  const organisation = useOrganisation();
  const [open, setOpen] = useState(false);
  const leave = useMutation({
    mutationFn: () => api(`/organisations/${organisation.id}/leave`, { method: "POST" }),
    onSuccess: openMyOrganisations,
  });
  return (
    <>
      <p className="text-ink-soft">{t("leave.body")}</p>
      <Button
        variant="secondary"
        onClick={() => {
          leave.reset();
          setOpen(true);
        }}
      >
        {t("leave.action")}
      </Button>
      {open && (
        <ConfirmDialog
          namespace="organisations"
          title={t("leave.confirm", { name: isolate(organisation.name) })}
          action={t("leave.action")}
          busy={leave.isPending}
          error={leave.error}
          onConfirm={() => leave.mutate()}
          onClose={() => setOpen(false)}
        >
          <p>{t("leave.body")}</p>
        </ConfirmDialog>
      )}
    </>
  );
}

function Delete() {
  const { t } = useTranslation("organisations");
  const organisation = useOrganisation();
  const [open, setOpen] = useState(false);
  const [typedName, setTypedName] = useState("");
  const remove = useMutation({
    mutationFn: () =>
      api(`/organisations/${organisation.id}`, { method: "DELETE", body: { name: typedName } }),
    onSuccess: openMyOrganisations,
  });
  return (
    <>
      <p className="text-ink-soft">{t("delete.body")}</p>
      <Button
        variant="danger"
        onClick={() => {
          remove.reset();
          setTypedName("");
          setOpen(true);
        }}
      >
        {t("delete.action")}
      </Button>
      {open && (
        <ConfirmDialog
          namespace="organisations"
          title={t("delete.confirm", { name: isolate(organisation.name) })}
          action={t("delete.action")}
          busy={remove.isPending}
          error={remove.error}
          onConfirm={() => remove.mutate()}
          onClose={() => setOpen(false)}
        >
          <p>{t("delete.body")}</p>
          <Field
            label={t("delete.typeName")}
            hint={organisation.name}
            value={typedName}
            onChange={(event) => setTypedName(event.target.value)}
            autoComplete="off"
            required
          />
        </ConfirmDialog>
      )}
    </>
  );
}
