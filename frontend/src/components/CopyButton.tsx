import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { copyText } from "@/lib/clipboard";
import { Button } from "./Button";

/** `what` names the copied thing, for example "amount", so several buttons on one page differ by name. */
export function CopyButton({ value, what }: { value: string; what: string }) {
  const { t } = useTranslation("payer-page");
  const [result, setResult] = useState<"copied" | "failed" | null>(null);

  useEffect(() => {
    if (result !== "copied") return;
    const timer = setTimeout(() => setResult(null), 2500);
    return () => clearTimeout(timer);
  }, [result]);

  async function handleClick() {
    setResult((await copyText(value)) ? "copied" : "failed");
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
      <Button variant="secondary" className="min-w-24" onClick={() => void handleClick()}>
        <span>
          {result === "copied" ? t("copy.done") : t("copy.action")}
          <span className="sr-only"> {what}</span>
        </span>
      </Button>
    </span>
  );
}
