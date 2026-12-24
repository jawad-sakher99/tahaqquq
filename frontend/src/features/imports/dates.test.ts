import { describe, expect, it } from "vitest";
import { readDate, sampleDate, spellDate } from "./dates";

const day = (date: Date | null) => date?.toISOString().slice(0, 10) ?? null;

describe("readDate", () => {
  it.each([
    ["03/04/2026", "DMY", "2026-04-03"],
    ["03/04/2026", "MDY", "2026-03-04"],
    ["3-4-26", "DMY", "2026-04-03"],
    ["2026-04-03", "YMD", "2026-04-03"],
    ["2026-04-03T23:59:59", "YMD", "2026-04-03"],
    ["03.04.2026 23:30", "DMY", "2026-04-03"],
    ["٠٣/٠٤/٢٠٢٦", "DMY", "2026-04-03"],
    ["۰۳/۰۴/۲۰۲۶", "DMY", "2026-04-03"],
    ["\u200f03\u200f/04\u200f/2026", "DMY", "2026-04-03"],
    ["29/02/2028", "DMY", "2028-02-29"],
  ] as const)("reads %j as %s", (cell, format, expected) => {
    expect(day(readDate(cell, format))).toBe(expected);
  });

  it.each([
    ["31/02/2026", "DMY"],
    ["29/02/2026", "DMY"],
    ["13/13/2026", "DMY"],
    ["25/12/2026", "MDY"],
    ["00/01/2026", "DMY"],
    ["2026-04-03", "DMY"],
    ["03/04/2026", "YMD"],
    ["03/04/026", "DMY"],
    ["12.500", "DMY"],
    ["Opening balance", "DMY"],
    ["", "YMD"],
  ] as const)("does not read %j as %s", (cell, format) => expect(readDate(cell, format)).toBeNull());
});

describe("sampleDate", () => {
  it("prefers a date that day-first and month-first read differently", () => {
    expect(sampleDate(["", "25/12/2026", "05/05/2026", "03/04/2026"])).toBe("03/04/2026");
  });

  it("falls back to any date, then to nothing", () => {
    expect(sampleDate(["Total", "25/12/2026"])).toBe("25/12/2026");
    expect(sampleDate(["Total", ""])).toBeNull();
    expect(sampleDate([])).toBeNull();
  });
});

it("spells the same day in both languages, with the month as a word", () => {
  const date = readDate("03/04/2026", "DMY");
  if (!date) throw new Error("not read");
  expect(spellDate(date, "en")).toBe("3 April 2026");
  expect(spellDate(date, "ar")).toMatch(/^3 [\u0600-\u06ff]+ 2026$/);
});
