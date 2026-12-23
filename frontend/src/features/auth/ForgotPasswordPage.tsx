import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/lib/api";
import { AuthForm } from "./AuthForm";
import { AuthPage, TextLink } from "./AuthPage";

export function ForgotPasswordPage() {
  const { t } = useTranslation("auth");
  const forgot = useMutation({
    mutationFn: (email: string) =>
      api<undefined>("/auth/forgot-password", { method: "POST", body: { email } }),
  });
  const back = (
    <p>
      <TextLink to="/sign-in">{t("forgot.back")}</TextLink>
    </p>
  );

  if (forgot.isSuccess) {
    return (
      <AuthPage key="sent" announce title={t("checkEmail.title")} intro={t("forgot.sent")}>
        <p dir="ltr" className="justify-self-start font-medium break-all">
          {forgot.variables}
        </p>
        <p className="text-ink-soft">{t("checkEmail.missing")}</p>
        {back}
      </AuthPage>
    );
  }
  return (
    <AuthPage title={t("forgot.title")} intro={t("forgot.intro")}>
      <AuthForm
        email
        submitLabel={t("forgot.action")}
        busy={forgot.isPending}
        error={forgot.error}
        onSubmit={({ email }) => forgot.mutate(email)}
      />
      {back}
    </AuthPage>
  );
}
