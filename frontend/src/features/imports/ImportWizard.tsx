import { useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { api } from "@/lib/api";
import { cx } from "@/lib/cx";
import { useOrganisation } from "@/lib/organisation";
import { ImportProgress } from "./ImportProgress";
import { MappingStep } from "./MappingStep";
import { PreviewStep } from "./PreviewStep";
import type { Mapping, MappingDraft, StatementImport, Upload } from "./types";

const STEPS = ["columns", "check", "import"];

function firstDraft({ suggested_mapping, layout, date_ambiguous }: Upload): MappingDraft {
  if (suggested_mapping) {
    // A saved layout holds the format the user chose. Anything else that can be read two ways is theirs to decide.
    return date_ambiguous && !layout ? { ...suggested_mapping, date_format: null } : suggested_mapping;
  }
  return {
    header_row: 0,
    date: null,
    date_format: null,
    amount_mode: "signed",
    amount: null,
    credit: null,
    debit: null,
    sender: null,
    note: null,
    reference: null,
  };
}

export function ImportWizard({ upload, onClose }: { upload: Upload; onClose: () => void }) {
  const { t } = useTranslation("imports");
  const { id } = useOrganisation();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(() => firstDraft(upload));
  // Set while the preview is open. A layout we recognise opens it straight away.
  const [mapping, setMapping] = useState<Mapping | null>(upload.layout && upload.suggested_mapping);
  const [started, setStarted] = useState<StatementImport | null>(null);

  const refreshHistory = () =>
    queryClient.invalidateQueries({ queryKey: ["organisations", id, "imports"], exact: true });

  const cancel = useMutation({
    mutationFn: () => api(`/organisations/${id}/imports/${upload.import.id}/cancel`, { method: "POST" }),
    onSuccess: () => {
      void refreshHistory();
      onClose();
    },
  });

  const current = started ? 2 : mapping ? 1 : 0;
  const cancelButton = (
    <Button variant="quiet" busy={cancel.isPending} onClick={() => cancel.mutate()}>
      {t("cancel")}
    </Button>
  );

  return (
    <div className="grid min-w-0 gap-6">
      <ol aria-label={t("steps.label")} className="flex flex-wrap gap-x-6 gap-y-2">
        {STEPS.map((step, index) => (
          <li
            key={step}
            aria-current={index === current ? "step" : undefined}
            className={cx(
              "border-b-2 pb-1",
              index === current
                ? "border-carbon text-carbon font-medium"
                : "text-ink-soft border-transparent",
            )}
          >
            {index + 1}. {t(`steps.${step}`)}
          </li>
        ))}
      </ol>
      {cancel.isError && <ErrorNotice namespace="imports" error={cancel.error} />}
      {started ? (
        <ImportProgress started={started} onClose={onClose} />
      ) : mapping ? (
        <PreviewStep
          upload={upload}
          mapping={mapping}
          onChangeColumns={() => setMapping(null)}
          onStarted={(item) => {
            void refreshHistory();
            setStarted(item);
          }}
          cancelButton={cancelButton}
        />
      ) : (
        <MappingStep
          upload={upload}
          draft={draft}
          onChange={setDraft}
          onDone={setMapping}
          cancelButton={cancelButton}
        />
      )}
    </div>
  );
}
