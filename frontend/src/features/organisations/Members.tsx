import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ConfirmDialog } from "@/components/Dialog";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Loading } from "@/components/Loading";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { MY_ORGANISATIONS_KEY, useOrganisation, type Role } from "@/lib/organisation";
import { useSession } from "@/lib/session";
import { RoleSelect } from "./RoleSelect";

interface Member {
  user_id: string;
  email: string;
  role: Role;
  joined_at: string;
}

export function Members() {
  const { t, i18n } = useTranslation("organisations");
  const { user } = useSession();
  const organisation = useOrganisation();
  const [changing, setChanging] = useState<Member | null>(null);
  const [removing, setRemoving] = useState<Member | null>(null);
  const members = useQuery({
    queryKey: ["organisations", organisation.id, "members"],
    queryFn: ({ signal }) =>
      api<{ items: Member[] }>(`/organisations/${organisation.id}/members`, { signal }),
  });

  if (members.isPending) return <Loading />;
  if (members.isError) return <ErrorNotice error={members.error} onRetry={() => void members.refetch()} />;
  return (
    <>
      <ul className="divide-rule w-full divide-y">
        {members.data.items.map((member) => (
          <li
            key={member.user_id}
            className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-3 first:pt-0"
          >
            <div className="min-w-0">
              <p className="font-medium break-all">
                <bdi dir="ltr">{member.email}</bdi>
                {member.user_id === user?.id && (
                  <span className="text-ink-soft font-normal"> {t("members.you")}</span>
                )}
              </p>
              <p className="text-ink-soft text-sm">
                {t("members.since", {
                  role: t(`roles.${member.role}`),
                  date: formatDate(member.joined_at, i18n.language),
                })}
              </p>
            </div>
            {organisation.can("manage_members") && (
              <div className="-ms-4 flex flex-wrap sm:ms-0">
                <Button
                  variant="quiet"
                  aria-label={t("members.changeRoleOf", { email: member.email })}
                  onClick={() => setChanging(member)}
                >
                  {t("members.changeRole")}
                </Button>
                {member.user_id !== user?.id && (
                  <Button
                    variant="quiet"
                    aria-label={t("members.removeWho", { email: member.email })}
                    onClick={() => setRemoving(member)}
                  >
                    {t("members.remove")}
                  </Button>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
      {changing && <ChangeRole member={changing} onClose={() => setChanging(null)} />}
      {removing && <RemoveMember member={removing} onClose={() => setRemoving(null)} />}
    </>
  );
}

function useMembersChanged() {
  const { id } = useOrganisation();
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["organisations", id, "members"] }),
      // The change can be to this person's own role.
      queryClient.invalidateQueries({ queryKey: MY_ORGANISATIONS_KEY }),
    ]);
}

function ChangeRole({ member, onClose }: { member: Member; onClose: () => void }) {
  const { t } = useTranslation("organisations");
  const { id } = useOrganisation();
  const changed = useMembersChanged();
  const [role, setRole] = useState(member.role);
  const save = useMutation({
    mutationFn: () =>
      api(`/organisations/${id}/members/${member.user_id}`, { method: "PATCH", body: { role } }),
    onSuccess: async () => {
      await changed();
      onClose();
    },
  });
  return (
    <ConfirmDialog
      namespace="organisations"
      title={t("members.changeRole")}
      action={t("members.saveRole")}
      variant="primary"
      busy={save.isPending}
      error={save.error}
      onConfirm={() => save.mutate()}
      onClose={onClose}
    >
      <p>
        <bdi dir="ltr" className="font-medium break-all">
          {member.email}
        </bdi>
      </p>
      <RoleSelect value={role} onChange={setRole} />
    </ConfirmDialog>
  );
}

function RemoveMember({ member, onClose }: { member: Member; onClose: () => void }) {
  const { t } = useTranslation("organisations");
  const { id } = useOrganisation();
  const changed = useMembersChanged();
  const remove = useMutation({
    mutationFn: () => api(`/organisations/${id}/members/${member.user_id}`, { method: "DELETE" }),
    onSuccess: async () => {
      await changed();
      onClose();
    },
  });
  return (
    <ConfirmDialog
      namespace="organisations"
      title={t("members.removeTitle")}
      action={t("members.remove")}
      busy={remove.isPending}
      error={remove.error}
      onConfirm={() => remove.mutate()}
      onClose={onClose}
    >
      <p>
        <bdi dir="ltr" className="font-medium break-all">
          {member.email}
        </bdi>
      </p>
      <p>{t("members.removeBody")}</p>
    </ConfirmDialog>
  );
}
