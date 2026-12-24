import { useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useEffect, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, Navigate, useNavigate } from "react-router";
import { SignOutButton } from "@/components/SignOutButton";
import { Button, buttonClass } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { Loading } from "@/components/Loading";
import { PageTitle } from "@/components/PageTitle";
import { api } from "@/lib/api";
import { MY_ORGANISATIONS_KEY, useMyOrganisations, type OrganisationSummary } from "@/lib/organisation";
import { clearReturnPath, readReturnPath } from "@/lib/returnPath";
import { useSession } from "@/lib/session";

/** /app, where sign-in ends: back to the page the person wanted, or into their organisation. */
export function ChooseOrganisation() {
  const { t } = useTranslation("organisations");
  const [returnPath] = useState(readReturnPath);
  useEffect(clearReturnPath, []);
  const organisations = useMyOrganisations();

  if (returnPath) return <Navigate to={returnPath} replace />;
  if (organisations.isPending) return <Loading />;
  if (organisations.isError) {
    return <ErrorNotice error={organisations.error} onRetry={() => void organisations.refetch()} />;
  }
  const [first, ...others] = organisations.data;
  if (!first) return <NewOrganisation />;
  if (others.length === 0) return <Navigate to={`/app/${first.id}`} replace />;

  return (
    <div className="grid max-w-xl gap-6 py-6">
      <PageTitle>{t("choose.title")}</PageTitle>
      <ul className="border-rule bg-surface divide-rule divide-y rounded-md border">
        {organisations.data.map((organisation) => (
          <li key={organisation.id}>
            <Link
              to={`/app/${organisation.id}`}
              className="hover:bg-carbon-wash flex min-h-14 flex-wrap items-center justify-between gap-x-4 px-4 py-3"
            >
              <bdi className="min-w-0 font-medium break-words">{organisation.name}</bdi>
              <span className="text-ink-soft text-sm">{t(`roles.${organisation.role}`)}</span>
            </Link>
          </li>
        ))}
      </ul>
      <Link to="/app/new" className={buttonClass("secondary", "justify-self-start")}>
        {t("new.link")}
      </Link>
      <AccountFooter />
    </div>
  );
}

export function NewOrganisation() {
  const { t } = useTranslation("organisations");
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const create = useMutation({
    mutationFn: () => api<OrganisationSummary>("/organisations", { method: "POST", body: { name } }),
    onSuccess: async (organisation) => {
      await queryClient.invalidateQueries({ queryKey: MY_ORGANISATIONS_KEY, refetchType: "all" });
      await navigate(`/app/${organisation.id}`);
    },
  });
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    create.mutate();
  };

  return (
    <div className="grid max-w-xl gap-6 py-6">
      <div className="grid gap-2">
        <PageTitle>{t("new.title")}</PageTitle>
        <p className="text-ink-soft">{t("new.intro")}</p>
      </div>
      <form onSubmit={submit} className="grid gap-4">
        <Field
          label={t("fields.name")}
          hint={t("fields.nameHint")}
          value={name}
          onChange={(event) => setName(event.target.value)}
          maxLength={100}
          pattern=".*\S.*"
          autoComplete="organization"
          required
        />
        {create.isError && <ErrorNotice error={create.error} namespace="organisations" />}
        <Button type="submit" busy={create.isPending} className="justify-self-start">
          {t("new.submit")}
        </Button>
      </form>
      <p className="text-ink-soft">{t("new.invited")}</p>
      <AccountFooter />
    </div>
  );
}

function AccountFooter() {
  const { t } = useTranslation("organisations");
  const { user } = useSession();
  return (
    <footer className="border-rule text-ink-soft flex flex-wrap items-center justify-between gap-x-4 border-t border-dashed pt-4">
      {user && (
        <p className="break-all">
          {t("shell.signedInAs")} <bdi dir="ltr">{user.email}</bdi>
        </p>
      )}
      <SignOutButton />
    </footer>
  );
}
