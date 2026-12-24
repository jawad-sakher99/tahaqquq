import { describe, expect, it } from "vitest";
import { fromFils, toFils } from "./fils";

describe("toFils", () => {
  it.each([
    ["15", 15_000],
    ["15.5", 15_500],
    ["15.05", 15_050],
    ["15.005", 15_005],
    [" 0.001 ", 1],
    ["0", 0],
    ["007", 7_000],
    ["١٥٫٥", 15_500],
    ["١٥.٥", 15_500],
    ["999999999.999", 999_999_999_999],
  ])("reads %s", (text, fils) => expect(toFils(text)).toBe(fils));

  it.each([
    "",
    " ",
    "1,500",
    "1٬500",
    "15,5",
    "15.",
    ".5",
    "15.0001",
    "-5",
    "+5",
    "1e3",
    "0x10",
    "15 JOD",
    "1 500",
    "1.5.0",
    "1000000000",
    "NaN",
    "Infinity",
  ])("refuses %j instead of guessing", (text) => expect(toFils(text)).toBeNull());
});

describe("fromFils", () => {
  it.each([
    [0, "0.000"],
    [1, "0.001"],
    [999, "0.999"],
    [15_500, "15.500"],
    [-1, "-0.001"],
    [-15_500, "-15.500"],
  ])("writes %i", (fils, text) => expect(fromFils(fils)).toBe(text));
});

it("adds amounts exactly where floats do not", () => {
  expect(0.1 + 0.2).not.toBe(0.3);
  expect(fromFils((toFils("0.1") ?? 0) + (toFils("0.2") ?? 0))).toBe("0.300");
  const share = toFils("33.333") ?? 0;
  expect((toFils("100") ?? 0) - 3 * share).toBe(1);
});
