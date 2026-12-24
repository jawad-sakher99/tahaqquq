import { useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router";
import { buttonClass } from "@/components/Button";
import { api, ApiError } from "@/lib/api";
import { clearSession } from "@/lib/session";
import { AuthForm } from "./AuthForm";
import { AuthPage, TextLink } from "./AuthPage";

export function ResetPasswordPage() {
  const { t } = useTranslation("auth");
  const client = useQueryClient();
  const token = useLocation().hash.slice(1);
  const reset = useMutation({
    mutationFn: (password: string) =>
      api<undefined>("/auth/reset-password", { method: "POST", body: { token, password } }),
    // Every session has ended, this browser's too.
    onSuccess: () => clearSession(client),
  });
  const newLink = (
    <p>
      <TextLink to="/forgot-password">{t("reset.newLink")}</TextLink>
    </p>
  );

  if (reset.isSuccess) {
    return (
      <AuthPage key="done" announce title={t("reset.doneTitle")} intro={t("reset.doneBody")}>
        <Link to="/sign-in" className={buttonClass("primary", "justify-self-start")}>
          {t("signIn.action")}
        </Link>
      </AuthPage>
    );
  }
  if (!token) {
    return (
      <AuthPage title={t("reset.title")} intro={t("linkIncomplete")}>
        {newLink}
      </AuthPage>
    );
  }
  return (
    <AuthPage title={t("reset.title")} intro={t("reset.intro")}>
      <AuthForm
        password="new"
        submitLabel={t("reset.action")}
        busy={reset.isPending}
        error={reset.error}
        onSubmit={({ password }) => reset.mutate(password)}
      />
      {reset.error instanceof ApiError && reset.error.code === "link_invalid" && newLink}
    </AuthPage>
  );
}
