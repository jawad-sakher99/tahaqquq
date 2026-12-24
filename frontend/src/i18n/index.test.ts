import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { chooseLanguage, initialLanguage } from ".";

beforeEach(() => localStorage.clear());
afterEach(() => {
  window.history.replaceState(null, "", "/");
  vi.resetModules();
});

describe("initialLanguage", () => {
  it.each([
    // The saved choice wins everywhere.
    ["en", "/p/abc", "ar-JO", "en"],
    ["ar", "/p/abc", "en-US", "ar"],
    ["ar", "/app", "en-US", "ar"],
    // Only the payer page follows the browser.
    [null, "/p/abc", "ar", "ar"],
    [null, "/p/abc", "AR-jo", "ar"],
    [null, "/p/abc", "fr-FR", "en"],
    [null, "/", "ar-JO", "en"],
    [null, "/app/p/abc", "ar-JO", "en"],
    [null, "/privacy", "ar-JO", "en"],
    // Something else in the storage is not a choice.
    ["fr", "/sign-in", "ar", "en"],
    ["", "/p/abc", "ar", "ar"],
  ] as const)("saved %s, page %s, browser %s: %s", (saved, path, browser, expected) => {
    expect(initialLanguage(saved, path, browser)).toBe(expected);
  });
});

it("turns the page around and remembers the choice", async () => {
  chooseLanguage("ar");
  await vi.waitFor(() => expect(document.documentElement.dir).toBe("rtl"));
  expect(document.documentElement.lang).toBe("ar");
  expect(localStorage.getItem("language")).toBe("ar");
  chooseLanguage("en");
  await vi.waitFor(() => expect(document.documentElement.dir).toBe("ltr"));
});

it("does not save the language it only detected", async () => {
  window.history.replaceState(null, "", "/p/some-token");
  vi.spyOn(navigator, "language", "get").mockReturnValue("ar-JO");
  vi.resetModules();
  const { default: fresh } = await import(".");
  expect(fresh.language).toBe("ar");
  expect(document.documentElement.dir).toBe("rtl");
  expect(localStorage.getItem("language")).toBeNull();
});

it("still starts when the browser blocks the storage, so a payer can open the link", async () => {
  vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
    throw new DOMException("denied", "SecurityError");
  });
  vi.resetModules();
  const { default: fresh } = await import(".");
  expect(fresh.language).toBe("en");
});
