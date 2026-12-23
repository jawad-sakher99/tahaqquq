import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { buttonClass } from "./Button";
import { PageTitle } from "./PageTitle";

export function NotFound() {
  const { t } = useTranslation();
  return (
    <section className="grid justify-items-start gap-4 py-12">
      <PageTitle>{t("notFound.title")}</PageTitle>
      <p className="text-ink-soft">{t("notFound.body")}</p>
      <Link to="/" className={buttonClass()}>
        {t("notFound.home")}
      </Link>
    </section>
  );
}
