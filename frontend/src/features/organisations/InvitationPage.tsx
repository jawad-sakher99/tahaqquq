import { useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useNavigate } from "react-router";
import { SignOutButton } from "@/components/SignOutButton";
import { Button, buttonClass } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Loading } from "@/components/Loading";
import { Notice } from "@/components/Notice";
import { PageTitle } from "@/components/PageTitle";
import { api } from "@/lib/api";
import { MY_ORGANISATIONS_KEY } from "@/lib/organisation";
import { saveReturnPath } from "@/lib/returnPath";
import { useSession } from "@/lib/session";

/** The emailed link is /invitation#token. A fragment is never sent to a server, so no log can hold it. */
export function InvitationPage() {
  const { t } = useTranslation("organisations");
  const { user, isLoading } = useSession();
  const { hash } = useLocation();
  const token = hash.slice(1);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const accept = useMutation({
    mutationFn: () =>
      api<{ organisation_id: string }>("/invitations/accept", { method: "POST", body: { token } }),
    onSuccess: async ({ organisation_id }) => {
      await queryClient.invalidateQueries({ queryKey: MY_ORGANISATIONS_KEY, refetchType: "all" });
      await navigate(`/app/${organisation_id}`, { replace: true });
    },
  });
  const comeBack = () => saveReturnPath(`/invitation${hash}`);

  return (
    <div className="grid max-w-xl justify-items-start gap-6 py-6">
      <PageTitle>{t("invitation.title")}</PageTitle>
      {!token ? (
        <Notice tone="problem">{t("invitation.noToken")}</Notice>
      ) : isLoading ? (
        <Loading />
      ) : user ? (
        <>
          <p>
            {t("shell.signedInAs")}{" "}
            <bdi dir="ltr" className="font-medium break-all">
              {user.email}
            </bdi>
          </p>
          <p className="text-ink-soft">{t("invitation.sameEmail")}</p>
          {accept.isError && <ErrorNotice error={accept.error} namespace="organisations" />}
          <Button busy={accept.isPending} onClick={() => accept.mutate()}>
            {t("invitation.accept")}
          </Button>
          <div className="border-rule flex flex-wrap items-start gap-2 border-t border-dashed pt-4">
            <Link to="/app" className={buttonClass("quiet")}>
              {t("invitation.organisations")}
            </Link>
            <SignOutButton />
          </div>
        </>
      ) : (
        <>
          <p className="text-ink-soft">{t("invitation.signInFirst")}</p>
          <div className="flex flex-wrap gap-3">
            <Link to="/sign-in" onClick={comeBack} className={buttonClass()}>
              {t("invitation.signIn")}
            </Link>
            <Link to="/sign-up" onClick={comeBack} className={buttonClass("secondary")}>
              {t("invitation.signUp")}
            </Link>
          </div>
          <p className="text-ink-soft text-sm">{t("invitation.afterSignUp")}</p>
        </>
      )}
    </div>
  );
}
