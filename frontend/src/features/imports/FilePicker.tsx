import { useMutation } from "@tanstack/react-query";
import { useRef, useState, type DragEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Notice } from "@/components/Notice";
import { SampleStatements } from "@/features/demo/SampleStatements";
import { useDemoMode } from "@/features/demo/config";
import { api } from "@/lib/api";
import { cx } from "@/lib/cx";
import { useOrganisation } from "@/lib/organisation";
import type { Upload } from "./types";

const MAX_BYTES = 5 * 1024 * 1024;

/** A quick answer before sending. The API checks the real content again. */
function problemWith(files: File[]): string | null {
  const [file] = files;
  if (!file || files.length > 1) return "file.oneOnly";
  const name = file.name.toLowerCase();
  if (![".csv", ".txt", ".xlsx"].some((ending) => name.endsWith(ending))) return "file.wrongType";
  if (file.size === 0) return "file.empty";
  if (file.size > MAX_BYTES) return "file.tooLarge";
  return null;
}

export function FilePicker({ onUploaded }: { onUploaded: (upload: Upload) => void }) {
  const { t } = useTranslation("imports");
  const { id } = useOrganisation();
  const input = useRef<HTMLInputElement>(null);
  const { isDemo } = useDemoMode();
  const [dragging, setDragging] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const upload = useMutation({
    mutationFn: (file: File) => {
      const body = new FormData();
      body.append("file", file);
      return api<Upload>(`/organisations/${id}/imports`, { method: "POST", body });
    },
    onSuccess: onUploaded,
  });

  function choose(files: File[]) {
    if (upload.isPending) return;
    upload.reset();
    const found = problemWith(files);
    setProblem(found);
    if (!found && files[0]) upload.mutate(files[0]);
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    choose(Array.from(event.dataTransfer.files));
  }

  if (isDemo) {
    return (
      <>
        <SampleStatements busy={upload.isPending} onChoose={(file) => choose([file])} />
        {upload.isError && <ErrorNotice namespace="imports" error={upload.error} />}
      </>
    );
  }
  return (
    <section aria-labelledby="import-file" className="grid gap-4">
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={drop}
        className={cx(
          "border-field grid justify-items-start gap-4 rounded-lg border-2 border-dashed p-6 sm:p-8",
          dragging ? "bg-carbon-wash border-carbon" : "bg-surface",
        )}
      >
        <div className="grid gap-1">
          <h2 id="import-file" className="text-xl">
            {t("file.title")}
          </h2>
          <p id="import-file-hint" className="text-ink-soft">
            {t("file.hint")}
          </p>
        </div>
        <input
          ref={input}
          type="file"
          accept=".csv,.txt,.xlsx"
          hidden
          aria-label={t("file.choose")}
          onChange={(event) => {
            const files = Array.from(event.target.files ?? []);
            event.target.value = ""; // The same file can be chosen again after it was corrected.
            if (files.length > 0) choose(files);
          }}
        />
        <Button
          busy={upload.isPending}
          aria-describedby="import-file-hint"
          onClick={() => input.current?.click()}
        >
          {t(upload.isPending ? "file.reading" : "file.choose")}
        </Button>
        <p className="text-ink-soft text-sm">{t("file.privacy")}</p>
      </div>
      {problem && <Notice tone="problem">{t(problem)}</Notice>}
      {upload.isError && <ErrorNotice namespace="imports" error={upload.error} />}
    </section>
  );
}
