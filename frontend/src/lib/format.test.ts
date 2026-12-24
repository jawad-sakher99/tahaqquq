import { describe, expect, it } from "vitest";
import { formatAmount, formatDate, formatDateTime } from "./format";

it("runs in a time zone that is not Jordan's", () => {
  expect(new Date("2026-01-10T12:00:00Z").getHours()).toBe(7);
});

describe("formatAmount", () => {
  it.each([
    ["0", "0.000"],
    ["15", "15.000"],
    ["15.5", "15.500"],
    ["999.999", "999.999"],
    ["1250.500", "1,250.500"],
    ["999999999.999", "999,999,999.999"],
    ["-1250.500", "-1,250.500"],
    ["-125.500", "-125.500"],
  ])("shows %s as %s", (amount, shown) => expect(formatAmount(amount)).toBe(shown));

  it("keeps every digit of an amount that a float would round", () => {
    expect(formatAmount("9007199254740993.001")).toBe("9,007,199,254,740,993.001");
  });
});

describe("dates", () => {
  it.each([
    ["2026-01-10T20:59:59Z", "10 Jan 2026"],
    ["2026-01-10T21:00:00Z", "11 Jan 2026"],
    ["2026-07-10T20:59:59Z", "10 Jul 2026"],
    ["2026-07-10T21:00:00Z", "11 Jul 2026"],
  ])("puts %s on the Jordan day %s", (iso, day) => expect(formatDate(iso, "en")).toBe(day));

  it("shows Jordan's clock", () => {
    expect(formatDateTime("2026-01-10T21:05:00Z", "en")).toMatch(/^11 Jan 2026, 00:05$/);
  });

  it("uses the digits 0-9 in Arabic, like bank statements do", () => {
    const text = formatDateTime("2026-01-10T21:05:00Z", "ar");
    expect(text).toMatch(/11.*2026/);
    expect(text).not.toMatch(/[٠-٩۰-۹]/);
    expect(text).toMatch(/[\u0600-\u06ff]/);
  });
});
