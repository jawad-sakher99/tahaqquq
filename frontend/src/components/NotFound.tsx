import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { buttonClass } from "./Button";

export function NotFound() {
  const { t } = useTranslation();
  return (
    <section className="grid justify-items-start gap-4 py-12">
      <h1 className="text-3xl">{t("notFound.title")}</h1>
      <p className="text-ink-soft">{t("notFound.body")}</p>
      <Link to="/" className={buttonClass()}>
        {t("notFound.home")}
      </Link>
    </section>
  );
}
