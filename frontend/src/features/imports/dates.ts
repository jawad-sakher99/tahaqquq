import type { DateFormat } from "./types";

export const DATE_FORMATS: DateFormat[] = ["DMY", "MDY", "YMD"];

// Three numbers at the start of the cell. Direction marks appear in dates copied from Arabic pages.
const DATE_PARTS =
  /^[\s\u200e\u200f\u061c]*(\d{1,4})[\s/.\u200e\u200f\u061c-]+(\d{1,2})[\s/.\u200e\u200f\u061c-]+(\d{1,4})(?!\d)/;

/** Reads a cell the way one format would, for the example only. The API does the real parsing. */
export function readDate(cell: string, format: DateFormat): Date | null {
  const digits = cell.replace(/[\u0660-\u0669\u06f0-\u06f9]/g, (digit) => String(digit.charCodeAt(0) & 15));
  const parts = DATE_PARTS.exec(digits)?.slice(1);
  if (!parts) return null;
  const yearText = parts[format.indexOf("Y")] ?? "";
  if (yearText.length !== 2 && yearText.length !== 4) return null;
  const year = Number(yearText) + (yearText.length === 2 ? 2000 : 0);
  const month = Number(parts[format.indexOf("M")]);
  const day = Number(parts[format.indexOf("D")]);
  const date = new Date(Date.UTC(year, month - 1, day));
  return date.getUTCMonth() === month - 1 && date.getUTCDate() === day ? date : null;
}

/** One of the user's own dates, if possible one that day-first and month-first read differently. */
export function sampleDate(cells: string[]): string | null {
  const readings = (cell: string) => DATE_FORMATS.map((format) => readDate(cell, format)?.getTime());
  const isUnclear = (cell: string) => {
    const [dayFirst, monthFirst] = readings(cell);
    return dayFirst !== undefined && monthFirst !== undefined && dayFirst !== monthFirst;
  };
  return (
    cells.find(isUnclear) ??
    cells.find((cell) => readings(cell).some((reading) => reading !== undefined)) ??
    null
  );
}

/** With the month as a word: "3/4/2026" would not show the user which number is the month. */
export function spellDate(date: Date, language: string): string {
  return new Intl.DateTimeFormat(language === "ar" ? "ar-JO-u-nu-latn" : "en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "Asia/Amman",
  }).format(date);
}
