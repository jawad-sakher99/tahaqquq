import { useTranslation } from "react-i18next";
import { Navigate } from "react-router";
import { Loading } from "@/components/Loading";
import { DemoSignIn } from "@/features/demo/DemoSignIn";
import { useDemoMode } from "@/features/demo/config";
import { ApiError } from "@/lib/api";
import { useSession, useSignIn } from "@/lib/session";
import { AuthForm } from "./AuthForm";
import { AuthPage, TextLink } from "./AuthPage";
import { ResendVerification } from "./ResendVerification";

export function SignInPage() {
  const { t } = useTranslation("auth");
  const { user, isLoading } = useSession();
  const signIn = useSignIn();
  const demo = useDemoMode();

  if (isLoading || demo.isPending) return <Loading />;
  if (user) return <Navigate to="/app" replace />;
  if (demo.isDemo) return <DemoSignIn />;
  const unverified = signIn.error instanceof ApiError && signIn.error.code === "email_not_verified";
  return (
    <AuthPage title={t("signIn.title")}>
      <AuthForm
        email
        password="current"
        submitLabel={t("signIn.action")}
        busy={signIn.isPending}
        error={signIn.error}
        onSubmit={signIn.mutate}
      />
      {unverified && signIn.variables && <ResendVerification email={signIn.variables.email} />}
      <p>
        <TextLink to="/forgot-password">{t("signIn.forgot")}</TextLink>
      </p>
      <p>
        {t("signIn.noAccount")} <TextLink to="/sign-up">{t("signUp.action")}</TextLink>
      </p>
    </AuthPage>
  );
}
