import { useTranslation } from "react-i18next";
import { Link, Outlet, useLocation } from "react-router";
import { DemoBanner } from "@/features/demo/DemoBanner";
import { useErrorMessage } from "@/lib/useErrorMessage";
import { useSession, useSignOut } from "@/lib/session";
import { Button, buttonClass } from "./Button";
import { LanguageSwitch } from "./LanguageSwitch";
import { Notice } from "./Notice";
import { ThemeSwitch } from "./ThemeSwitch";

function AccountLinks() {
  const { t } = useTranslation("auth");
  const message = useErrorMessage();
  const { user, isLoading } = useSession();
  const signOut = useSignOut();
  if (isLoading) return null;
  if (!user) {
    return (
      <Link to="/sign-in" className={buttonClass("quiet")}>
        {t("signIn.action")}
      </Link>
    );
  }
  return (
    <>
      {signOut.isError && <Notice tone="problem">{message(signOut.error)}</Notice>}
      <Link to="/app" className={buttonClass("quiet")}>
        {t("openApp")}
      </Link>
      <Button variant="quiet" busy={signOut.isPending} onClick={() => signOut.mutate()}>
        {t("signOut")}
      </Button>
    </>
  );
}

export function PublicLayout() {
  const { t } = useTranslation();
  // A payer opens one private link and has no account, so a sign-in link there would only confuse.
  const isPayerPage = useLocation().pathname.startsWith("/p/");
  return (
    <>
      <a
        href="#content"
        className="bg-carbon text-on-carbon sr-only rounded-md px-4 py-2 focus:not-sr-only focus:absolute focus:m-2"
      >
        {t("skipToContent")}
      </a>
      <DemoBanner />
      <header className="mx-auto flex w-full max-w-5xl flex-wrap items-center justify-between gap-4 px-4 py-4">
        <Link to="/" className="text-carbon rounded-sm text-xl font-bold">
          {t("appName")}
        </Link>
        <div className="flex flex-wrap items-center justify-end">
          {!isPayerPage && <AccountLinks />}
          <LanguageSwitch />
          <ThemeSwitch />
        </div>
      </header>
      <main id="content" tabIndex={-1} className="mx-auto w-full max-w-5xl px-4 pb-16 outline-none">
        <Outlet />
      </main>
    </>
  );
}
