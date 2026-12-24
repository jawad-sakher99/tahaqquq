import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import "@/i18n";
import script from "../../public/theme.js?raw";
import { ThemeSwitch } from "./ThemeSwitch";

let systemDark = false;
let systemChanged: () => void = () => undefined;

const theme = () => document.documentElement.dataset.theme;
const browserColour = () => document.querySelector<HTMLMetaElement>("meta[name=theme-color]")?.content;
// eslint-disable-next-line @typescript-eslint/no-implied-eval -- the page runs this file as a plain script
const runScript = () => (new Function(script) as () => void)();

beforeEach(() => {
  localStorage.clear();
  systemDark = false;
  document.head.innerHTML = '<meta name="theme-color" content="" />';
  delete document.documentElement.dataset.theme;
  vi.stubGlobal("matchMedia", () => ({
    get matches() {
      return systemDark;
    },
    addEventListener: (_type: string, listener: () => void) => {
      systemChanged = listener;
    },
  }));
});
afterEach(cleanup);

it("follows the device until the person chooses, also when the device changes", () => {
  runScript();
  expect(theme()).toBe("light");
  systemDark = true;
  systemChanged();
  expect(theme()).toBe("dark");
  localStorage.setItem("theme", "light");
  systemChanged();
  expect(theme()).toBe("light");
});

it("applies and remembers a choice at once, and the browser's own bar changes too", async () => {
  runScript();
  const light = browserColour();
  render(<ThemeSwitch />);
  const select = screen.getByLabelText("Colours");
  expect(select).toHaveValue("system");
  await userEvent.selectOptions(select, "Dark");
  expect(theme()).toBe("dark");
  expect(browserColour()).not.toBe(light);
  expect(localStorage.getItem("theme")).toBe("dark");
  await userEvent.selectOptions(select, "Same as device");
  expect(theme()).toBe("light");
});

it("still applies the device's theme when the browser blocks the storage", () => {
  systemDark = true;
  vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
    throw new DOMException("denied", "SecurityError");
  });
  expect(runScript).not.toThrow();
  expect(theme()).toBe("dark");
});
