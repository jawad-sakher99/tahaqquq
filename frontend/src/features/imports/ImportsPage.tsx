import { useState } from "react";
import { useTranslation } from "react-i18next";
import { focusContent } from "@/components/MainContent";
import { PageTitle } from "@/components/PageTitle";
import { useOrganisation } from "@/lib/organisation";
import { FilePicker } from "./FilePicker";
import { ImportHistory } from "./ImportHistory";
import { ImportWizard } from "./ImportWizard";
import type { Upload } from "./types";

export function ImportsPage() {
  const { t } = useTranslation("imports");
  const { can } = useOrganisation();
  const [upload, setUpload] = useState<Upload | null>(null);
  const canImport = can("import_statements");
  const close = () => {
    setUpload(null);
    focusContent(); // The step that had the focus is gone.
  };

  return (
    <div className="grid gap-8">
      <header className="grid gap-2">
        <PageTitle>{t("title")}</PageTitle>
        <p className="text-ink-soft max-w-prose">{t("intro")}</p>
      </header>
      {canImport && upload ? (
        <ImportWizard key={upload.import.id} upload={upload} onClose={close} />
      ) : (
        <>
          {canImport && <FilePicker onUploaded={setUpload} />}
          <ImportHistory />
        </>
      )}
    </div>
  );
}
