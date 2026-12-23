import { useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { INPUT_CLASS } from "@/components/Field";
import { cx } from "@/lib/cx";

export function CopyLink({ url }: { url: string }) {
  const { t } = useTranslation("payers");
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [result, setResult] = useState<"copied" | "copyFailed" | null>(null);

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setResult("copied");
    } catch {
      input.current?.select(); // The browser refused, so leave the link ready to copy by hand.
      setResult("copyFailed");
    }
  }

  return (
    <div className="grid gap-1.5">
      <label htmlFor={id} className="font-medium">
        {t("link.label")}
      </label>
      <div className="flex flex-wrap gap-2">
        <input
          ref={input}
          id={id}
          dir="ltr"
          readOnly
          value={url}
          aria-describedby={`${id}-note`}
          onFocus={(event) => event.target.select()}
          className={cx(INPUT_CLASS, "min-w-0 flex-1 basis-56")}
        />
        <Button variant="secondary" onClick={() => void copy()}>
          {t("link.copy")}
        </Button>
      </div>
      <p id={`${id}-note`} className="text-ink-soft text-sm">
        {t("link.once")}
      </p>
      <p role="status" className="text-sm font-medium">
        {result && t(`link.${result}`)}
      </p>
    </div>
  );
}
