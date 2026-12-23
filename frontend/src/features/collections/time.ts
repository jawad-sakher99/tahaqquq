// The organiser types Jordan time, whatever the time zone of the device. The API gets UTC.

/** Jordan's clock at this moment, as "2026-01-10T09:00:00". */
function ammanClock(moment: number): string {
  return new Date(moment).toLocaleString("sv-SE", { timeZone: "Asia/Amman" }).replace(" ", "T");
}

/** For a datetime-local input. */
export function toAmmanInput(iso: string | null): string {
  return iso ? ammanClock(Date.parse(iso)).slice(0, 16) : "";
}

export function fromAmmanInput(value: string): string | null {
  if (!value) return null;
  const asIfUtc = Date.parse(`${value}Z`);
  const offsetAt = (moment: number) => Date.parse(`${ammanClock(moment)}Z`) - moment;
  // Twice, because the first guess can fall on the other side of a clock change (Jordan had them until 2022).
  const guess = asIfUtc - offsetAt(asIfUtc);
  return new Date(asIfUtc - offsetAt(guess)).toISOString();
}
