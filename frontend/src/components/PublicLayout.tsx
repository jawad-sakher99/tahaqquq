import { Suspense } from "react";
import { useTranslation } from "react-i18next";
import { Link, Outlet, useLocation } from "react-router";
import { DemoBanner } from "@/features/demo/DemoBanner";
import { useSession } from "@/lib/session";
import { buttonClass } from "./Button";
import { LanguageSwitch } from "./LanguageSwitch";
import { MainContent, SkipLink } from "./MainContent";
import { SignOutButton } from "./SignOutButton";
import { ThemeSwitch } from "./ThemeSwitch";

function AccountLinks() {
  const { t } = useTranslation("auth");
  const { user, isLoading } = useSession();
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
      <Link to="/app" className={buttonClass("quiet")}>
        {t("openApp")}
      </Link>
      <SignOutButton />
    </>
  );
}

export function PublicLayout() {
  const { t } = useTranslation();
  // A payer opens one private link and has no account, so a sign-in link there would only confuse.
  const isPayerPage = useLocation().pathname.startsWith("/p/");
  return (
    <>
      <SkipLink />
      <DemoBanner />
      <header className="mx-auto flex w-full max-w-5xl flex-wrap items-center justify-between gap-4 px-4 py-4">
        <Link to="/" className="text-carbon inline-flex min-h-11 items-center rounded-sm text-xl font-bold">
          {t("appName")}
        </Link>
        <div className="flex flex-wrap items-center justify-end">
          {!isPayerPage && (
            <Suspense>
              <AccountLinks />
            </Suspense>
          )}
          <ThemeSwitch />
          <LanguageSwitch />
        </div>
      </header>
      <MainContent className="mx-auto max-w-5xl px-4 pb-16">
        <Outlet />
      </MainContent>
    </>
  );
}
