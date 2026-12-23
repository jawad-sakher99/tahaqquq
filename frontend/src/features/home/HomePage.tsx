import { useTranslation } from "react-i18next";
import { CodeCells } from "@/components/CodeCells";
import { PageTitle } from "@/components/PageTitle";

export function HomePage() {
  const { t } = useTranslation("home");
  return (
    <div className="grid items-center gap-10 py-6 md:grid-cols-[1.1fr_1fr] md:py-16">
      <section className="grid gap-5">
        <PageTitle className="text-3xl sm:text-4xl">{t("title")}</PageTitle>
        <p className="text-ink-soft max-w-prose text-lg">{t("intro")}</p>
      </section>
      <figure className="border-rule bg-surface grid gap-5 rounded-lg border p-5">
        <div className="grid gap-2">
          <p className="text-ink-soft text-sm">{t("noteLabel")}</p>
          <CodeCells code="TQ-7K3M9P" />
        </div>
        <div className="border-rule grid gap-2 border-t border-dashed pt-5">
          <p className="text-ink-soft text-sm">{t("statementLabel")}</p>
          <p dir="ltr" className="flex justify-between gap-4 tabular-nums">
            <span>TQ-7K3M9P</span>
            <span>15.000</span>
          </p>
          <p className="text-matched font-medium">{t("matched")}</p>
        </div>
        <figcaption className="text-ink-soft text-sm">{t("caption")}</figcaption>
      </figure>
    </div>
  );
}
