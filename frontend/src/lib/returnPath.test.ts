import { expect, it } from "vitest";
import { clearReturnPath, readReturnPath, saveReturnPath } from "./returnPath";

it("brings a person back to a page of this app", () => {
  saveReturnPath("/invitation#token");
  expect(readReturnPath()).toBe("/invitation#token");
  clearReturnPath();
  expect(readReturnPath()).toBeNull();
});

it.each([
  "//evil.example",
  "/\\evil.example",
  "https://evil.example",
  "javascript:alert(1)",
  "/\t/evil.example",
])("never sends anyone to %j", (path) => {
  saveReturnPath(path);
  expect(readReturnPath()).toBeNull();
});
