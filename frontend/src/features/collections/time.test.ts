import { expect, it } from "vitest";
import { fromAmmanInput, toAmmanInput } from "./time";

it.each([
  ["2026-01-10T00:00", "2026-01-09T21:00:00.000Z"],
  ["2026-07-10T09:30", "2026-07-10T06:30:00.000Z"],
  // Until 2022 Jordan's winter was UTC+2.
  ["2021-01-10T09:30", "2021-01-10T07:30:00.000Z"],
  ["2021-07-10T09:30", "2021-07-10T06:30:00.000Z"],
])("reads %s as Jordan time and shows it again", (typed, iso) => {
  expect(fromAmmanInput(typed)).toBe(iso);
  expect(toAmmanInput(iso)).toBe(typed);
});

it("keeps every hour of the days on which Jordan changed its clocks", () => {
  for (const day of ["2021-03-25", "2021-03-27", "2021-10-28", "2021-10-30"]) {
    for (let hour = 0; hour < 24; hour += 1) {
      const typed = `${day}T${String(hour).padStart(2, "0")}:00`;
      expect(toAmmanInput(fromAmmanInput(typed))).toBe(typed);
    }
  }
});

it("leaves an empty date empty", () => {
  expect(fromAmmanInput("")).toBeNull();
  expect(toAmmanInput(null)).toBe("");
});
