import { useTranslation } from "react-i18next";
import { Button } from "./Button";
import { PageTitle } from "./PageTitle";

/** Also shown when a part of the app cannot be downloaded, for example right after a new version went live. */
export function ErrorPage() {
  const { t } = useTranslation();
  return (
    <main className="mx-auto grid max-w-5xl justify-items-start gap-4 px-4 py-12">
      <PageTitle>{t("crash.title")}</PageTitle>
      <p className="text-ink-soft">{t("crash.body")}</p>
      <Button onClick={() => location.reload()}>{t("crash.reload")}</Button>
    </main>
  );
}
