import { useId, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { INPUT_CLASS } from "@/components/Field";
import { Notice } from "@/components/Notice";
import { cx } from "@/lib/cx";
import { DATE_FORMATS, readDate, sampleDate, spellDate } from "./dates";
import { StepHeading } from "./StepHeading";
import type { Mapping, MappingDraft, Upload } from "./types";

type Role = "date" | "amount" | "credit" | "debit" | "sender" | "note" | "reference";

const ROLES: Record<Mapping["amount_mode"], Role[]> = {
  signed: ["date", "amount", "sender", "note", "reference"],
  split: ["date", "credit", "debit", "sender", "note", "reference"],
};
const REQUIRED: Record<Mapping["amount_mode"], Role[]> = {
  signed: ["date", "amount"],
  split: ["date", "credit", "debit"],
};

interface MappingStepProps {
  upload: Upload;
  draft: MappingDraft;
  onChange: (draft: MappingDraft) => void;
  onDone: (mapping: Mapping) => void;
  cancelButton: ReactNode;
}

export function MappingStep({ upload, draft, onChange, onDone, cancelButton }: MappingStepProps) {
  const { t, i18n } = useTranslation("imports");
  const name = useId();
  const [checked, setChecked] = useState(false);
  const { rows } = upload;
  const roles = ROLES[draft.amount_mode];
  const columns = Array.from({ length: Math.max(0, ...rows.map((row) => row.length)) }, (_, index) => index);

  const roleOf = (column: number) => roles.find((role) => draft[role] === column);
  const dateColumn = draft.date;
  const sample =
    dateColumn === null
      ? null
      : sampleDate(rows.slice(draft.header_row + 1).map((row) => row[dateColumn] ?? ""));

  function setRole(column: number, role: Role | "") {
    const next = { ...draft };
    for (const other of roles) if (next[other] === column) next[other] = null;
    if (role) next[role] = column;
    // What we knew about the date format belonged to the old column.
    if (next.date !== draft.date) next.date_format = null;
    onChange(next);
  }

  const missing = [
    ...REQUIRED[draft.amount_mode].filter((role) => draft[role] === null),
    ...(draft.date_format ? [] : ["dateFormat"]),
  ];

  function finish() {
    setChecked(true);
    if (missing.length === 0 && draft.date_format) onDone({ ...draft, date_format: draft.date_format });
  }

  return (
    <section className="grid min-w-0 gap-6">
      <div className="grid gap-2">
        <StepHeading>{t("map.title")}</StepHeading>
        <p className="text-ink-soft max-w-prose">{t("map.intro")}</p>
      </div>

      <fieldset className="grid gap-2">
        <legend className="mb-2 font-medium">{t("map.amountMode")}</legend>
        {(["signed", "split"] as const).map((mode) => (
          <label key={mode} className="flex min-h-11 items-center gap-3">
            <input
              type="radio"
              name={`${name}-mode`}
              className="accent-carbon size-5 shrink-0"
              checked={draft.amount_mode === mode}
              onChange={() =>
                onChange({ ...draft, amount_mode: mode, amount: null, credit: null, debit: null })
              }
            />
            {t(`map.${mode}`)}
          </label>
        ))}
      </fieldset>

      <div className="grid min-w-0 gap-2">
        <p id={`${name}-table`} className="font-medium">
          {t("map.table")}
        </p>
        <div
          role="region"
          aria-labelledby={`${name}-table`}
          tabIndex={0}
          className="border-rule bg-surface max-h-[30rem] scroll-ps-24 scroll-pt-28 overflow-auto rounded-md border"
        >
          {/* Separate borders: collapsed ones do not move with sticky cells. */}
          <table className="border-separate border-spacing-0 text-sm">
            <thead>
              <tr>
                <th
                  scope="col"
                  className="border-rule bg-surface sticky start-0 top-0 z-20 border-e border-b p-2 text-start align-bottom font-medium"
                >
                  {t("map.headerRow")}
                </th>
                {columns.map((column) => {
                  const role = roleOf(column);
                  const id = `${name}-column-${column}`;
                  return (
                    <th
                      key={column}
                      scope="col"
                      className={cx(
                        "border-rule sticky top-0 z-10 min-w-44 border-b p-2 text-start font-normal",
                        role ? "bg-carbon-wash" : "bg-surface",
                      )}
                    >
                      <label htmlFor={id} className="mb-1 block max-w-60 truncate">
                        {t("map.column", { number: column + 1 })}{" "}
                        <bdi className="font-medium">{rows[draft.header_row]?.[column]}</bdi>
                      </label>
                      <select
                        id={id}
                        className={INPUT_CLASS}
                        value={role ?? ""}
                        onChange={(event) => setRole(column, event.target.value as Role | "")}
                      >
                        <option value="">{t("map.ignore")}</option>
                        {roles.map((option) => (
                          <option key={option} value={option}>
                            {t(`roles.${option}`)}
                          </option>
                        ))}
                      </select>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => {
                const isHeader = index === draft.header_row;
                return (
                  <tr
                    key={index}
                    className={cx(isHeader && "font-semibold", index < draft.header_row && "text-ink-soft")}
                  >
                    <th
                      scope="row"
                      className={cx(
                        "border-rule sticky start-0 border-e border-b font-normal",
                        isHeader ? "bg-carbon-wash" : "bg-surface",
                      )}
                    >
                      <label className="flex min-h-11 items-center gap-2 px-2 tabular-nums">
                        <input
                          type="radio"
                          name={`${name}-header`}
                          className="accent-carbon size-5 shrink-0"
                          aria-label={t("map.headerRowNumber", { number: index + 1 })}
                          checked={isHeader}
                          onChange={() => onChange({ ...draft, header_row: index })}
                        />
                        {index + 1}
                      </label>
                    </th>
                    {columns.map((column) => (
                      <td
                        key={column}
                        dir="auto"
                        className={cx(
                          "border-rule max-w-72 border-b px-3 py-2 break-words",
                          (isHeader || roleOf(column)) && "bg-carbon-wash",
                        )}
                      >
                        {row[column]}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      <fieldset className="grid gap-2">
        <legend className="mb-2 font-medium">{t("map.dateFormat")}</legend>
        {upload.date_ambiguous && draft.date_format === null && (
          <Notice tone="warning">{t("map.dateAmbiguous")}</Notice>
        )}
        {sample && (
          <p className="text-ink-soft">
            {t("map.dateSample")} <bdi className="text-ink font-medium">{sample}</bdi>
          </p>
        )}
        {DATE_FORMATS.map((format) => {
          const reading = sample && readDate(sample, format);
          return (
            <label key={format} className="flex min-h-11 items-center gap-3">
              <input
                type="radio"
                name={`${name}-date`}
                className="accent-carbon size-5 shrink-0"
                checked={draft.date_format === format}
                onChange={() => onChange({ ...draft, date_format: format })}
              />
              <span>
                {t(`dateFormats.${format}`)}
                {sample && (
                  <span className="text-ink-soft block text-sm">
                    {reading
                      ? t("map.dateReadAs", { date: spellDate(reading, i18n.language) })
                      : t("map.dateDoesNotFit")}
                  </span>
                )}
              </span>
            </label>
          );
        })}
      </fieldset>

      {checked && missing.length > 0 && (
        <Notice tone="problem">
          <p>{t("map.missing")}</p>
          <ul className="list-disc ps-5">
            {missing.map((item) => (
              <li key={item}>{t(`missing.${item}`)}</li>
            ))}
          </ul>
        </Notice>
      )}
      <div className="flex flex-wrap gap-3">
        <Button onClick={finish}>{t("map.check")}</Button>
        {cancelButton}
      </div>
    </section>
  );
}
