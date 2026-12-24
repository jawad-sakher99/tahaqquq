import { expect, it } from "vitest";
import { noteParts } from "./noteParts";

const CODE = "TQ-7K3M9P";
const marked = (note: string, codes = [CODE]) =>
  noteParts(note, codes)
    .filter(({ kind }) => kind !== "plain")
    .map(({ text, kind }) => `${kind}:${text}`);

it.each(["TQ-7K3M9P", "tq7k3m9p", "TQ 7K3 M9P", "TQ-٧K٣M٩P", "TQ–7K3M9P"])(
  "marks the code in %j",
  (written) => {
    expect(marked(`رسوم ${written} شكرا`)).toEqual([`code:${written}`]);
  },
);

it("marks only the one wrong character", () => {
  expect(marked("fees TQ-7K4M9P thanks")).toEqual(["code:TQ-7K", "wrong:4", "code:M9P"]);
});

it("marks nothing when two characters differ", () => {
  expect(marked("fees TQ-7K44 9P")).toEqual([]);
});

it("never loses or repeats text, also with overlapping and repeated codes", () => {
  for (const note of ["", CODE, `${CODE}${CODE}`, `a ${CODE} b TQ-8K3M9P c`, "TQ-", "سلام TQ 7k3m9p"]) {
    const parts = noteParts(note, [CODE, "TQ-8K3M9P", CODE]);
    expect(parts.map(({ text }) => text).join("")).toBe(note);
  }
});
