import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Loading } from "@/components/Loading";
import { api } from "@/lib/api";
import { useOrganisation } from "@/lib/organisation";

interface Sample {
  name: string;
  content: string;
}

interface SampleStatementsProps {
  busy: boolean;
  onChoose: (file: File) => void;
}

/** Takes the place of the file picker in the demo, where nobody should add a real statement. */
export function SampleStatements({ busy, onChoose }: SampleStatementsProps) {
  const { t } = useTranslation("demo");
  const { id } = useOrganisation();
  const samples = useQuery({
    queryKey: ["organisations", id, "demo-statements"],
    queryFn: () => api<{ items: Sample[] }>(`/organisations/${id}/demo-statements`),
  });

  return (
    <section aria-labelledby="sample-statements" className="grid gap-4">
      <div className="grid gap-1">
        <h2 id="sample-statements" className="text-xl">
          {t("statements.title")}
        </h2>
        <p className="text-ink-soft max-w-prose">{t("statements.intro")}</p>
      </div>
      {samples.isPending ? (
        <Loading />
      ) : samples.isError ? (
        <ErrorNotice error={samples.error} namespace="demo" onRetry={() => void samples.refetch()} />
      ) : samples.data.items.length === 0 ? (
        <p>{t("statements.empty")}</p>
      ) : (
        <ul className="border-field divide-rule bg-surface divide-y divide-dashed rounded-lg border-2 border-dashed">
          {samples.data.items.map(({ name, content }) => (
            <li key={name} className="flex flex-wrap items-center justify-between gap-4 p-4 sm:px-6">
              <div className="grid max-w-prose gap-1">
                <h3 id={`sample-${name}`}>{t(`statements.${name}.title`)}</h3>
                <p className="text-ink-soft text-sm">{t(`statements.${name}.body`)}</p>
              </div>
              <Button
                variant="secondary"
                busy={busy}
                aria-describedby={`sample-${name}`}
                onClick={() => onChoose(new File([content], `${name}.csv`, { type: "text/csv" }))}
              >
                {t("statements.choose")}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
