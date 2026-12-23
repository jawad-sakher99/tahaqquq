import { useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { Notice } from "@/components/Notice";
import { ApiError } from "@/lib/api";
import { useErrorMessage } from "@/lib/useErrorMessage";
import { useImportPayers, type ImportedPayer } from "./api";
import { downloadCsv } from "./csv";

const SHOWN_LINES = 100;

const focusOnce = (element: HTMLElement | null) => element?.focus();

/** The column names stay in English in both languages, because other tools read this file. */
function download(payers: ImportedPayer[]) {
  downloadCsv("tahaqquq-payers.csv", [
    ["name", "code", "amount", "link"],
    ...payers.map((payer) => [payer.payer_name, payer.reference, payer.amount_due, payer.page_url]),
  ]);
}

export function ImportPayers({ collectionId, onClose }: { collectionId: string; onClose: () => void }) {
  const { t } = useTranslation("payers");
  const message = useErrorMessage("payers");
  const send = useImportPayers(collectionId);
  const [file, setFile] = useState<File | null>(null);

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    if (!file) return;
    const form = new FormData();
    form.set("file", file);
    // The links cannot be read again, so they are saved at once and not only when someone asks.
    send.mutate(form, { onSuccess: (result) => download(result.items) });
  }

  if (send.data) {
    const { items, ignored_columns: ignored } = send.data;
    return (
      // The form that had the focus is gone.
      <div ref={focusOnce} tabIndex={-1} className="grid gap-4 outline-none">
        <Notice tone="success">
          <p className="font-medium">{t("import.done", { count: items.length })}</p>
        </Notice>
        <p className="max-w-prose">{t("import.downloaded")}</p>
        {ignored.length > 0 && (
          <Notice tone="warning">{t("import.ignored", { columns: ignored.join(", ") })}</Notice>
        )}
        <div className="flex flex-wrap gap-3">
          <Button onClick={() => download(items)}>{t("import.download")}</Button>
          <Button variant="quiet" onClick={onClose}>
            {t("close")}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <h3 className="text-lg">{t("import.title")}</h3>
      <div className="grid max-w-prose gap-2">
        <p>{t("import.columns")}</p>
        <p className="text-ink-soft text-sm">{t("import.rules")}</p>
      </div>
      <Field
        label={t("import.file")}
        hint={t("import.limits")}
        type="file"
        accept=".csv,text/csv,text/plain"
        required
        autoFocus
        onChange={(event) => {
          setFile(event.target.files?.[0] ?? null);
          send.reset();
        }}
      />
      {send.isError && (
        <Notice tone="problem">
          <p>{message(send.error)}</p>
          <BadLines error={send.error} />
        </Notice>
      )}
      <div className="flex flex-wrap gap-3">
        <Button type="submit" busy={send.isPending} disabled={!file}>
          {t("import.submit")}
        </Button>
        <Button variant="quiet" disabled={send.isPending} onClick={onClose}>
          {t("close")}
        </Button>
      </div>
    </form>
  );
}

function BadLines({ error }: { error: unknown }) {
  const { t } = useTranslation("payers");
  if (!(error instanceof ApiError) || error.code !== "payer_file_bad_lines") return null;
  const lines = error.details as { line: number; reasons: string[] }[];
  return (
    <>
      {/* It scrolls, so the keyboard must be able to reach it. */}
      <ul tabIndex={0} aria-label={t("import.badLines")} className="mt-2 grid max-h-64 gap-1 overflow-y-auto">
        {lines.slice(0, SHOWN_LINES).map(({ line, reasons }) => (
          <li key={line}>
            <span className="font-medium">{t("import.line", { line })}</span>{" "}
            {reasons.map((reason) => t(`reasons.${reason}`)).join(" ")}
          </li>
        ))}
      </ul>
      {lines.length > SHOWN_LINES && (
        <p className="mt-2">{t("import.moreLines", { shown: SHOWN_LINES, total: lines.length })}</p>
      )}
    </>
  );
}
