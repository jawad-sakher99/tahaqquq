import { useEffect, useState } from "react";
import { recall, remember } from "@/lib/storage";

/** `code` is the physical key, so the same key works with an Arabic layout. `cap` is what a Latin keyboard shows. */
export const SHORTCUTS = [
  { command: "next", code: "KeyJ", cap: "J" },
  { command: "previous", code: "KeyK", cap: "K" },
  { command: "choose", code: "Digit1", cap: "1 – 5" },
  { command: "confirm", code: "KeyC", cap: "C" },
  { command: "reject", code: "KeyR", cap: "R" },
  { command: "rejectAll", code: "KeyX", cap: "X" },
  { command: "dismiss", code: "KeyD", cap: "D" },
  { command: "split", code: "KeyS", cap: "S" },
  { command: "search", code: "Slash", cap: "/" },
  { command: "undo", code: "KeyU", cap: "U" },
  { command: "help", code: "Slash", cap: "?" },
] as const;

export type Command = (typeof SHORTCUTS)[number]["command"];
export type Handlers = Partial<Record<Command, (digit: number) => void>>;

const NOT_TYPING = new Set(["radio", "checkbox", "button", "submit"]);

function isTyping(target: EventTarget | null) {
  if (target instanceof HTMLInputElement) return !NOT_TYPING.has(target.type);
  return (
    target instanceof HTMLTextAreaElement ||
    target instanceof HTMLSelectElement ||
    (target instanceof HTMLElement && target.isContentEditable)
  );
}

function commandOf(event: KeyboardEvent): Command | undefined {
  if (event.code === "Slash") return event.shiftKey ? "help" : "search";
  if (event.shiftKey) return undefined;
  if (/^(Digit|Numpad)[1-5]$/.test(event.code)) return "choose";
  return SHORTCUTS.find((shortcut) => shortcut.code === event.code)?.command;
}

export function useShortcuts(enabled: boolean, handlers: Handlers) {
  useEffect(() => {
    if (!enabled) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing || event.defaultPrevented)
        return;
      if (isTyping(event.target) || document.querySelector("dialog[open]")) return;
      const command = commandOf(event);
      const run = command && handlers[command];
      if (!run) return;
      event.preventDefault();
      // A key that is held down may move through the list, but must never decide about more than one transfer.
      if (event.repeat && command !== "next" && command !== "previous") return;
      run(Number(event.code.slice(-1)));
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [enabled, handlers]);
}

const STORAGE_KEY = "review-shortcuts";

/** Single-key shortcuts can disturb speech input, so they can be switched off (WCAG 2.1.4). */
export function useShortcutSetting() {
  const [enabled, setEnabled] = useState(() => recall(STORAGE_KEY) !== "off");
  const change = (on: boolean) => {
    remember(STORAGE_KEY, on ? "on" : "off");
    setEnabled(on);
  };
  return [enabled, change] as const;
}
