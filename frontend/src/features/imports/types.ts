export interface StatementImport {
  id: string;
  status: "uploaded" | "queued" | "running" | "done" | "failed" | "cancelled";
  total_rows: number;
  imported_rows: number;
  duplicate_rows: number;
  bad_rows: number;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export type DateFormat = "DMY" | "MDY" | "YMD";

/** Columns and `header_row` count from 0. */
export interface Mapping {
  header_row: number;
  date: number | null;
  date_format: DateFormat;
  amount_mode: "signed" | "split";
  amount: number | null;
  credit: number | null;
  debit: number | null;
  sender: number | null;
  note: number | null;
  reference: number | null;
}

/** What the user is still filling in: the date format stays empty until they choose it. */
export type MappingDraft = Omit<Mapping, "date_format"> & { date_format: DateFormat | null };

export interface Upload {
  import: StatementImport;
  rows: string[][];
  suggested_mapping: Mapping | null;
  layout: { id: string; name: string } | null;
  date_ambiguous: boolean;
}

export interface Preview {
  valid_rows: number;
  duplicate_rows: number;
  bad_rows: { line: number; reason: string }[];
  rows: {
    line: number;
    booked_at: string;
    amount: string;
    direction: "in" | "out";
    sender_name: string;
    note: string;
    bank_reference: string | null;
  }[];
  warnings: string[];
}

export function isActive(item: StatementImport): boolean {
  return item.status === "queued" || item.status === "running";
}
