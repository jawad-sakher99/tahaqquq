import { act, cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import "@/i18n";
import { fakeApi, renderInOrganisation } from "@/features/review/testing";
import { ImportWizard } from "./ImportWizard";
import type { Upload } from "./types";

const upload: Upload = {
  import: {
    id: "one",
    status: "uploaded",
    total_rows: 1,
    imported_rows: 0,
    duplicate_rows: 0,
    bad_rows: 0,
    error: null,
    created_at: "2026-12-24T10:00:00Z",
    finished_at: null,
  },
  rows: [],
  suggested_mapping: {
    header_row: 0,
    date: 0,
    date_format: "DMY",
    amount_mode: "signed",
    amount: 1,
    credit: null,
    debit: null,
    sender: null,
    note: null,
    reference: null,
  },
  layout: { id: "layout", name: "Sample bank" },
  date_ambiguous: false,
};

const wait = (ms = 50) => act(() => new Promise((resolve) => setTimeout(resolve, ms)));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it.each([
  [/^Import \d/, "start"],
  [/^Cancel/, "cancel"],
])("does not ask for the preview again while the import changes: %s", async (button, action) => {
  const preview = { valid_rows: 1, duplicate_rows: 0, bad_rows: [], rows: [], warnings: [] };
  const { sent } = fakeApi({ suggested: [] }, (path) =>
    path.endsWith("/preview")
      ? new Response(JSON.stringify(preview))
      : path.endsWith(action)
        ? new Promise<Response>(() => {}) // The server has saved the change, and its answer is still on the way.
        : undefined,
  );
  const { client } = renderInOrganisation(<ImportWizard upload={upload} onClose={() => {}} />);
  await wait();
  const previews = () => sent.filter(({ path }) => path.endsWith("/preview")).length;
  expect(previews()).toBe(1);

  // Another person's change refreshes it.
  await act(() => client.invalidateQueries({ queryKey: ["organisations", "org"] }));
  expect(previews()).toBe(2);

  fireEvent.click(screen.getByRole("button", { name: button }));
  await wait();
  expect(sent.at(-1)?.path).toBe(`imports/one/${action}`);
  await act(() => client.invalidateQueries({ queryKey: ["organisations", "org"] }));
  await wait();
  expect(previews()).toBe(2);
});
