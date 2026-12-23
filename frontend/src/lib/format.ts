import type { Language } from "@/i18n";

// Bank statements and reference codes use 0-9, so Arabic screens do too.
const LOCALES: Record<Language, string> = { ar: "ar-JO-u-nu-latn", en: "en-GB" };

/** Keeps a name or a code in one piece inside a sentence that runs in the other direction. */
export const isolate = (text: string) => `\u2068${text}\u2069`;

/** Money arrives as a string such as "1250.500" and is never turned into a float. */
export function formatAmount(amount: string): string {
  const [whole = "0", fraction = ""] = amount.split(".");
  return `${whole.replace(/\B(?=(\d{3})+$)/g, ",")}.${fraction.padEnd(3, "0")}`;
}

export function formatDateTime(iso: string, language: string): string {
  return new Intl.DateTimeFormat(LOCALES[language as Language], {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Asia/Amman",
  }).format(new Date(iso));
}

export function formatDate(iso: string, language: string): string {
  return new Intl.DateTimeFormat(LOCALES[language as Language], {
    dateStyle: "medium",
    timeZone: "Asia/Amman",
  }).format(new Date(iso));
}
