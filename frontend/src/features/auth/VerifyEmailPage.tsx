import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router";
import { Button, buttonClass } from "@/components/Button";
import { Notice } from "@/components/Notice";
import { api } from "@/lib/api";
import { useErrorMessage } from "@/lib/useErrorMessage";
import { AuthPage, TextLink } from "./AuthPage";

export function VerifyEmailPage() {
  const { t } = useTranslation("auth");
  const message = useErrorMessage("auth");
  const token = useLocation().hash.slice(1);
  const verify = useMutation({
    mutationFn: () => api<undefined>("/auth/verify-email", { method: "POST", body: { token } }),
  });

  if (verify.isSuccess) {
    return (
      <AuthPage key="done" announce title={t("verify.doneTitle")} intro={t("verify.doneBody")}>
        <Link to="/sign-in" className={buttonClass("primary", "justify-self-start")}>
          {t("signIn.action")}
        </Link>
      </AuthPage>
    );
  }
  if (!token) {
    return (
      <AuthPage title={t("verify.title")} intro={t("linkIncomplete")}>
        <p>
          <TextLink to="/sign-in">{t("signIn.action")}</TextLink>
        </p>
      </AuthPage>
    );
  }
  // A button instead of confirming on load: mail scanners open links, and each link works only once.
  return (
    <AuthPage title={t("verify.title")} intro={t("verify.intro")}>
      {verify.isError && (
        <Notice tone="problem">
          <p>{message(verify.error)}</p>
        </Notice>
      )}
      <Button className="justify-self-start" busy={verify.isPending} onClick={() => verify.mutate()}>
        {t("verify.action")}
      </Button>
      {verify.isError && (
        <p>
          {t("verify.failedHelp")} <TextLink to="/sign-in">{t("signIn.action")}</TextLink>
        </p>
      )}
    </AuthPage>
  );
}
