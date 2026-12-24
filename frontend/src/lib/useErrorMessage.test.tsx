import { renderHook } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import i18n from "@/i18n";
import { ApiError } from "./api";
import { useErrorMessage } from "./useErrorMessage";

const error = (code: string, requestId: string | null = "req-7") =>
  new ApiError(409, { code, message: "text for developers", details: null, request_id: requestId });

async function message(problem: unknown, namespace?: string) {
  await i18n.loadNamespaces(["review", "payers"]);
  const { result } = renderHook(() => useErrorMessage(namespace));
  return result.current(problem);
}

afterEach(() => i18n.changeLanguage("en"));

it("uses the feature's own sentence first, then the common one", async () => {
  expect(await message(error("already_reversed"), "review")).toBe("This confirmation was already undone.");
  expect(await message(error("network"), "review")).toMatch(/^Could not reach the server/);
});

it("never shows a code or the developers' text, but gives the number to report", async () => {
  const text = await message(error("brand_new_code"), "review");
  expect(text).toContain("req-7");
  expect(text).not.toMatch(/brand_new_code|developers|errors\./);
  expect(await message(new TypeError("x is undefined"))).not.toMatch(/undefined|errors\./);
});

it("does not fall back to English on an Arabic page", async () => {
  await i18n.changeLanguage("ar");
  for (const code of ["already_reversed", "network", "brand_new_code"]) {
    expect((await message(error(code), "review")).replace("req-7", "")).not.toMatch(/[A-Za-z]/);
  }
});
