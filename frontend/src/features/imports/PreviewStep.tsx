import { useIsMutating, useQuery } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Amount } from "@/components/Amount";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { Loading } from "@/components/Loading";
import { Notice } from "@/components/Notice";
import { api } from "@/lib/api";
import { useOrganisation } from "@/lib/organisation";
import { spellDate } from "./dates";
import { StepHeading } from "./StepHeading";
import type { Mapping, Preview, StatementImport, Upload } from "./types";

// A wrong column makes every row bad, up to 20,000 of them. The first ones already show what is wrong.
const BAD_ROWS_SHOWN = 100;

interface PreviewStepProps {
  upload: Upload;
  mapping: Mapping;
  onChangeColumns: () => void;
  onStarted: (item: StatementImport) => void;
  cancelButton: ReactNode;
}

export function PreviewStep({ upload, mapping, onChangeColumns, onStarted, cancelButton }: PreviewStepProps) {
  const { t, i18n } = useTranslation("imports");
  const { id } = useOrganisation();
  const [layoutName, setLayoutName] = useState("");
  const path = `/organisations/${id}/imports/${upload.import.id}`;
  const usesSavedLayout = upload.layout !== null && mapping === upload.suggested_mapping;

  const preview = useQuery({
    queryKey: ["organisations", id, "imports", upload.import.id, "preview", mapping],
    queryFn: ({ signal }) => api<Preview>(`${path}/preview`, { method: "POST", body: { mapping }, signal }),
    // Starting or cancelling announces itself to every open page, also to this one. The preview of an import that is
    // no longer open would be an error.
    enabled: useIsMutating() === 0,
  });
  const start = useMutation({
    mutationFn: () =>
      api<StatementImport>(`${path}/start`, {
        method: "POST",
        body: { mapping, save_layout_as: layoutName.trim() || null },
      }),
    onSuccess: onStarted,
  });
  const data = preview.data;
  const canStart = data !== undefined && data.valid_rows > 0;

  return (
    <section className="grid min-w-0 gap-6">
      <div className="grid gap-2">
        <StepHeading>{t("preview.title")}</StepHeading>
        {usesSavedLayout && (
          <p className="max-w-prose">
            {t("preview.recognised")} <bdi className="font-medium">{upload.layout?.name}</bdi>
          </p>
        )}
        <p className="text-ink-soft max-w-prose">
          {t("preview.dates", { format: t(`dateFormats.${mapping.date_format}`) })}
        </p>
      </div>

      {preview.isPending && <Loading />}
      {preview.isError && (
        <ErrorNotice namespace="imports" error={preview.error} onRetry={() => void preview.refetch()} />
      )}
      {data && (
        <>
          <dl className="border-rule divide-rule max-w-md divide-y border-y">
            {(
              [
                ["valid", data.valid_rows],
                ["duplicate", data.duplicate_rows],
                ["bad", data.bad_rows.length],
              ] as const
            ).map(([kind, count]) => (
              <div key={kind} className="flex justify-between gap-4 py-2">
                <dt>{t(`preview.${kind}`)}</dt>
                <dd className="font-semibold tabular-nums">{count}</dd>
              </div>
            ))}
          </dl>

          {data.warnings.includes("may_repeat") && (
            <Notice tone="warning">
              <p>{t("preview.mayRepeat")}</p>
            </Notice>
          )}
          {data.warnings.includes("partial_day") && (
            <Notice tone="warning">
              <p className="font-medium">{t("preview.partialDayTitle")}</p>
              <p className="max-w-prose">{t("preview.partialDay")}</p>
            </Notice>
          )}
          {data.valid_rows === 0 && (
            <Notice>{t(data.duplicate_rows > 0 ? "preview.nothingNew" : "preview.nothingValid")}</Notice>
          )}

          {data.bad_rows.length > 0 && (
            <div className="grid gap-2">
              <h3 id="bad-rows" className="text-lg">
                {t("preview.badTitle")}
              </h3>
              <p className="text-ink-soft">{t("preview.badHint")}</p>
              <ul
                aria-labelledby="bad-rows"
                tabIndex={0}
                className="border-rule bg-surface divide-rule max-h-72 divide-y overflow-auto rounded-md border"
              >
                {data.bad_rows.slice(0, BAD_ROWS_SHOWN).map((row) => (
                  <li key={row.line} className="flex gap-4 px-3 py-2">
                    <span className="shrink-0 font-medium">{t("preview.line", { number: row.line })}</span>
                    <span>{t([`reasons.${row.reason}`, "reasons.unknown"])}</span>
                  </li>
                ))}
              </ul>
              {data.bad_rows.length > BAD_ROWS_SHOWN && (
                <p className="text-ink-soft">
                  {t("preview.moreBad", { count: data.bad_rows.length - BAD_ROWS_SHOWN })}
                </p>
              )}
            </div>
          )}

          {data.rows.length > 0 && (
            <div className="grid min-w-0 gap-2">
              <h3 id="preview-rows" className="text-lg">
                {t("preview.rowsTitle", { count: data.rows.length })}
              </h3>
              <div
                role="region"
                aria-labelledby="preview-rows"
                tabIndex={0}
                className="border-rule bg-surface max-h-[30rem] overflow-auto rounded-md border"
              >
                <table className="w-full border-separate border-spacing-0 text-sm">
                  <thead>
                    <tr>
                      {["line", "date", "direction", "amount", "sender", "note", "reference"].map(
                        (column) => (
                          <th
                            key={column}
                            scope="col"
                            className="border-rule bg-surface sticky top-0 border-b px-3 py-2 text-start font-medium whitespace-nowrap"
                          >
                            {t(`table.${column}`)}
                          </th>
                        ),
                      )}
                    </tr>
                  </thead>
                  <tbody className="[&_td]:border-rule [&_td]:border-b [&_td]:px-3 [&_td]:py-2">
                    {data.rows.map((row) => (
                      <tr key={row.line}>
                        <td className="tabular-nums">{row.line}</td>
                        <td className="whitespace-nowrap">
                          {spellDate(new Date(row.booked_at), i18n.language)}
                        </td>
                        <td className="whitespace-nowrap">{t(`directions.${row.direction}`)}</td>
                        <td className="whitespace-nowrap tabular-nums">
                          <Amount value={row.amount} currency />
                        </td>
                        <td dir="auto" className="min-w-32">
                          {row.sender_name}
                        </td>
                        <td dir="auto" className="min-w-48">
                          {row.note}
                        </td>
                        <td>
                          <bdi dir="ltr">{row.bank_reference}</bdi>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}

      <form
        className="grid gap-5"
        onSubmit={(event) => {
          event.preventDefault();
          if (canStart) start.mutate();
        }}
      >
        {canStart && !usesSavedLayout && (
          <div className="max-w-md">
            <Field
              label={t("preview.layoutName")}
              hint={t("preview.layoutHint")}
              maxLength={80}
              value={layoutName}
              onChange={(event) => setLayoutName(event.target.value)}
            />
          </div>
        )}
        {start.isError && <ErrorNotice namespace="imports" error={start.error} />}
        <div className="flex flex-wrap gap-3">
          {canStart && (
            <Button type="submit" busy={start.isPending}>
              {t("preview.import", { count: data.valid_rows })}
            </Button>
          )}
          <Button variant="secondary" disabled={start.isPending} onClick={onChangeColumns}>
            {t("preview.changeColumns")}
          </Button>
          {cancelButton}
        </div>
      </form>
    </section>
  );
}
