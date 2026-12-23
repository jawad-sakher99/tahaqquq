import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "./Button";

/** For browsers inside other apps and pages without HTTPS, where the clipboard API is missing or refused. */
function copyWithSelection(value: string): boolean {
  const area = document.createElement("textarea");
  area.value = value;
  area.readOnly = true;
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.append(area);
  area.select();
  try {
    // eslint-disable-next-line @typescript-eslint/no-deprecated -- nothing replaces it where the API is refused
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    area.remove();
  }
}

async function copy(value: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch {
    return copyWithSelection(value);
  }
}

/** `what` names the copied thing, for example "amount", so several buttons on one page differ by name. */
export function CopyButton({ value, what }: { value: string; what: string }) {
  const { t } = useTranslation("payer-page");
  const [result, setResult] = useState<"copied" | "failed" | null>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (result !== "copied") return;
    const timer = setTimeout(() => setResult(null), 2500);
    return () => clearTimeout(timer);
  }, [result]);

  async function handleClick() {
    const copied = await copy(value);
    // The selection fallback moves the focus away.
    button.current?.focus();
    setResult(copied ? "copied" : "failed");
  }

  return (
    <span className="inline-flex flex-wrap items-center justify-end gap-x-3">
      <span
        role="status"
        className={result === "failed" ? "text-problem max-w-52 text-end text-sm" : "sr-only"}
      >
        {result === "copied" && t("copy.announce", { what })}
        {result === "failed" && t("copy.failed")}
      </span>
      <Button ref={button} variant="secondary" className="min-w-24" onClick={() => void handleClick()}>
        <span>
          {result === "copied" ? t("copy.done") : t("copy.action")}
          <span className="sr-only"> {what}</span>
        </span>
      </Button>
    </span>
  );
}
