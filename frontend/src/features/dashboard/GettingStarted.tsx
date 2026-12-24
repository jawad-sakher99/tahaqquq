import { useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Button, buttonClass } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { focusContent } from "@/components/MainContent";
import type { Dashboard } from "@/features/reports/api";
import { api } from "@/lib/api";
import { cx } from "@/lib/cx";
import { useOrganisation } from "@/lib/organisation";

/** The way from an empty organisation to the first confirmed payment. What is done comes from the real data. */
export function GettingStarted({ data }: { data: Dashboard }) {
  const { t } = useTranslation("dashboard");
  const { id, can } = useOrganisation();
  const usable = data.collections.find((collection) => collection.status !== "closed");
  const steps = [
    { name: "collection", done: data.collections.length > 0, to: "collections/new" },
    {
      name: "payers",
      done: Object.values(data.counts).some((count) => count > 0),
      to: usable ? `collections/${usable.id}` : "collections",
    },
    { name: "statement", done: data.last_import?.status === "done", to: "imports" },
    // Nothing tells whether someone has finished reviewing, so this step is never ticked.
    { name: "review", done: false, to: "review" },
  ];
  const next = steps.find((step) => !step.done);

  return (
    <section aria-labelledby="getting-started" className="grid max-w-2xl gap-4">
      <h2 id="getting-started" className="text-xl">
        {t("start.title")}
      </h2>
      <ol className="border-rule bg-surface divide-rule divide-y divide-dashed rounded-md border">
        {steps.map((step, index) => (
          <li
            key={step.name}
            aria-current={step === next ? "step" : undefined}
            className="grid grid-cols-[1.5rem_minmax(0,1fr)] gap-x-3 px-4 py-4"
          >
            <span
              aria-hidden
              className={cx("font-semibold", step.done ? "text-matched" : step === next && "text-carbon")}
            >
              {step.done ? "✓" : index + 1}
            </span>
            <div className="grid justify-items-start gap-1">
              <h3 className={step === next ? "font-semibold" : "font-medium"}>
                {t(`start.${step.name}.title`)}
                {step.done && <span className="sr-only"> {t("start.done")}</span>}
              </h3>
              {!step.done && <p className="text-ink-soft">{t(`start.${step.name}.body`)}</p>}
              {step === next && (
                <Link to={`/app/${id}/${step.to}`} className={buttonClass("primary", "mt-2")}>
                  {t(`start.${step.name}.action`)}
                </Link>
              )}
            </div>
          </li>
        ))}
      </ol>
      {can("manage_organisation") && data.collections.length === 0 && data.last_import === null && (
        <SampleData />
      )}
    </section>
  );
}

function SampleData() {
  const { t } = useTranslation("dashboard");
  const { id } = useOrganisation();
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["organisations", id] });
  const fill = useMutation({
    mutationFn: () => api(`/organisations/${id}/sample-data`, { method: "POST" }),
    onSuccess: async () => {
      await refresh();
      focusContent(); // The button is gone, and the page now shows the sample collection.
    },
    // Also after an error: someone else may have filled the organisation in the meantime.
    onError: () => void refresh(),
  });
  return (
    <div className="grid justify-items-start gap-3">
      <p className="text-ink-soft max-w-prose">{t("sample.body")}</p>
      {fill.isError && <ErrorNotice error={fill.error} namespace="dashboard" />}
      <Button variant="secondary" busy={fill.isPending} onClick={() => fill.mutate()}>
        {t("sample.action")}
      </Button>
    </div>
  );
}
