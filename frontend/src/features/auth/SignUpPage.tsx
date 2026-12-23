import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/lib/api";
import { AuthForm } from "./AuthForm";
import { AuthPage, TextLink } from "./AuthPage";
import { ResendVerification } from "./ResendVerification";

export function SignUpPage() {
  const { t, i18n } = useTranslation("auth");
  const signUp = useMutation({
    mutationFn: (values: { email: string; password: string }) =>
      api<undefined>("/auth/sign-up", { method: "POST", body: { ...values, language: i18n.language } }),
  });

  if (signUp.isSuccess) {
    const { email } = signUp.variables;
    return (
      <AuthPage key="sent" announce title={t("checkEmail.title")} intro={t("signUp.sent")}>
        <p dir="ltr" className="justify-self-start font-medium break-all">
          {email}
        </p>
        <p className="text-ink-soft">{t("checkEmail.missing")}</p>
        <ResendVerification email={email} />
      </AuthPage>
    );
  }
  return (
    <AuthPage title={t("signUp.title")} intro={t("signUp.intro")}>
      <AuthForm
        email
        password="new"
        submitLabel={t("signUp.action")}
        busy={signUp.isPending}
        error={signUp.error}
        onSubmit={signUp.mutate}
      />
      <p>
        {t("signUp.haveAccount")} <TextLink to="/sign-in">{t("signIn.action")}</TextLink>
      </p>
    </AuthPage>
  );
}
