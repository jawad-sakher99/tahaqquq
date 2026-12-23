import { useTranslation } from "react-i18next";
import { Link, Outlet } from "react-router";
import { LanguageSwitch } from "./LanguageSwitch";

export function PublicLayout() {
  const { t } = useTranslation();
  return (
    <>
      <a
        href="#content"
        className="bg-carbon text-on-carbon sr-only rounded-md px-4 py-2 focus:not-sr-only focus:absolute focus:m-2"
      >
        {t("skipToContent")}
      </a>
      <header className="mx-auto flex w-full max-w-5xl items-center justify-between gap-4 px-4 py-4">
        <Link to="/" className="text-carbon rounded-sm text-xl font-bold">
          {t("appName")}
        </Link>
        <LanguageSwitch />
      </header>
      <main id="content" tabIndex={-1} className="mx-auto w-full max-w-5xl px-4 pb-16 outline-none">
        <Outlet />
      </main>
    </>
  );
}
