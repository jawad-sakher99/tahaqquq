/** Money is added and compared as whole fils (1 JOD = 1000 fils), so no float ever touches an amount. */

/** Reads "15", "15.5" or "١٥٫٥". Returns null for anything that is not clearly an amount, such as "1,500". */
export function toFils(text: string): number | null {
  const plain = text
    .trim()
    .replace(/[٠-٩]/g, (digit) => String(digit.charCodeAt(0) - 0x660))
    .replace("٫", ".");
  const [, whole, fraction = ""] = /^(\d{1,9})(?:\.(\d{1,3}))?$/.exec(plain) ?? [];
  return whole === undefined ? null : Number(whole + fraction.padEnd(3, "0"));
}

export function fromFils(fils: number): string {
  const digits = String(Math.abs(fils)).padStart(4, "0");
  return `${fils < 0 ? "-" : ""}${digits.slice(0, -3)}.${digits.slice(-3)}`;
}
