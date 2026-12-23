import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router";
import { buttonClass } from "@/components/Button";
import { api, ApiError } from "@/lib/api";
import { AuthForm } from "./AuthForm";
import { AuthPage, TextLink } from "./AuthPage";

export function VerifyEmailPage() {
  const { t } = useTranslation("auth");
  const token = useLocation().hash.slice(1);
  const verify = useMutation({
    mutationFn: (password: string) =>
      api<undefined>("/auth/verify-email", { method: "POST", body: { token, password } }),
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
  // The password proves that the person who opens the link is the one who signed up with this address.
  return (
    <AuthPage title={t("verify.title")} intro={t("verify.intro")}>
      <AuthForm
        password="current"
        submitLabel={t("verify.action")}
        busy={verify.isPending}
        error={verify.error}
        onSubmit={({ password }) => verify.mutate(password)}
      />
      {verify.error instanceof ApiError && verify.error.code === "invalid_credentials" && (
        <p>
          {t("verify.wrongPassword")} <TextLink to="/forgot-password">{t("reset.newLink")}</TextLink>
        </p>
      )}
      {verify.error instanceof ApiError && verify.error.code === "link_invalid" && (
        <p>
          {t("verify.failedHelp")} <TextLink to="/sign-in">{t("signIn.action")}</TextLink>
        </p>
      )}
    </AuthPage>
  );
}
