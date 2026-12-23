/** A spreadsheet runs a cell that starts with one of these as a formula. A leading quote makes it plain text. */
function cell(value: string): string {
  const safe = /^\s*[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return `"${safe.replaceAll('"', '""')}"`;
}

/** Saves rows as a CSV file. The byte order mark makes Excel read Arabic correctly. */
export function downloadCsv(name: string, rows: string[][]) {
  const text = "\uFEFF" + rows.map((row) => row.map(cell).join(",")).join("\r\n") + "\r\n";
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  // Some browsers start reading the file only after this call returns.
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
