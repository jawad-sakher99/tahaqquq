import { useState } from "react";
import { useTranslation } from "react-i18next";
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

  return (
    <div className="grid gap-8 py-6">
      <header className="grid gap-2">
        <h1 className="text-3xl">{t("title")}</h1>
        <p className="text-ink-soft max-w-prose">{t("intro")}</p>
      </header>
      {canImport && upload ? (
        <ImportWizard key={upload.import.id} upload={upload} onClose={() => setUpload(null)} />
      ) : (
        <>
          {canImport && <FilePicker onUploaded={setUpload} />}
          <ImportHistory />
        </>
      )}
    </div>
  );
}
