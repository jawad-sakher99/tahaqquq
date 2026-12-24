import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ConfirmDialog } from "@/components/Dialog";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { Loading } from "@/components/Loading";
import { Notice } from "@/components/Notice";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useOrganisation, type Role } from "@/lib/organisation";
import { RoleSelect } from "./RoleSelect";

interface Invitation {
  id: string;
  email: string;
  role: Role;
  expires_at: string;
}

export function Invitations() {
  const { t, i18n } = useTranslation("organisations");
  const { id } = useOrganisation();
  const queryClient = useQueryClient();
  const queryKey = ["organisations", id, "invitations"];
  const path = `/organisations/${id}/invitations`;
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [cancelling, setCancelling] = useState<Invitation | null>(null);

  const invitations = useQuery({
    queryKey,
    queryFn: ({ signal }) => api<{ items: Invitation[] }>(path, { signal }),
  });
  const invite = useMutation({
    mutationFn: () => api<Invitation>(path, { method: "POST", body: { email: email.trim(), role } }),
    onSuccess: () => setEmail(""),
    // Also after an error: when only the email fails, the invitation exists and can be cancelled.
    onSettled: () => queryClient.invalidateQueries({ queryKey }),
  });
  const cancel = useMutation({
    mutationFn: (invitation: Invitation) => api(`${path}/${invitation.id}`, { method: "DELETE" }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey });
      setCancelling(null);
    },
  });
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    invite.mutate();
  };

  return (
    <>
      <form onSubmit={submit} className="grid w-full gap-4">
        <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_14rem]">
          <Field
            label={t("fields.email")}
            hint={t("fields.emailHint")}
            type="email"
            dir="ltr"
            autoComplete="off"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />
          <RoleSelect value={role} onChange={setRole} />
        </div>
        {invite.isError && <ErrorNotice error={invite.error} namespace="organisations" />}
        {invite.isSuccess && (
          <Notice tone="success">
            {t("invitations.sent")} <bdi dir="ltr">{invite.data.email}</bdi>
          </Notice>
        )}
        <Button type="submit" busy={invite.isPending} className="justify-self-start">
          {t("invitations.send")}
        </Button>
      </form>

      {invitations.isPending ? (
        <Loading />
      ) : invitations.isError ? (
        <ErrorNotice error={invitations.error} onRetry={() => void invitations.refetch()} />
      ) : invitations.data.items.length === 0 ? (
        <p className="text-ink-soft">{t("invitations.empty")}</p>
      ) : (
        <ul
          aria-label={t("invitations.waiting")}
          className="divide-rule border-rule w-full divide-y border-t"
        >
          {invitations.data.items.map((invitation) => (
            <li
              key={invitation.id}
              className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-3"
            >
              <div className="min-w-0">
                <p className="font-medium break-all">
                  <bdi dir="ltr">{invitation.email}</bdi>
                </p>
                <p className="text-ink-soft text-sm">
                  {t(
                    new Date(invitation.expires_at) > new Date()
                      ? "invitations.until"
                      : "invitations.expired",
                    {
                      role: t(`roles.${invitation.role}`),
                      date: formatDateTime(invitation.expires_at, i18n.language),
                    },
                  )}
                </p>
              </div>
              <Button
                variant="quiet"
                className="-ms-4 sm:ms-0"
                aria-label={t("invitations.cancelWho", { email: invitation.email })}
                onClick={() => {
                  cancel.reset();
                  setCancelling(invitation);
                }}
              >
                {t("invitations.cancel")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {cancelling && (
        <ConfirmDialog
          namespace="organisations"
          title={t("invitations.cancelTitle")}
          action={t("invitations.cancel")}
          busy={cancel.isPending}
          error={cancel.error}
          onConfirm={() => cancel.mutate(cancelling)}
          onClose={() => setCancelling(null)}
        >
          <p>
            <bdi dir="ltr" className="font-medium break-all">
              {cancelling.email}
            </bdi>
          </p>
          <p>{t("invitations.cancelBody")}</p>
        </ConfirmDialog>
      )}
    </>
  );
}
