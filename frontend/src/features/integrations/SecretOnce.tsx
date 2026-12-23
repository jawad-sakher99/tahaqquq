import { useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { INPUT_CLASS } from "@/components/Field";
import { focusContent } from "@/components/MainContent";
import { copyText } from "@/lib/clipboard";
import { cx } from "@/lib/cx";

/** A secret the server will not show again. It stays until the person says it is saved. */
export function SecretOnce({ label, value, onDone }: { label: string; value: string; onDone: () => void }) {
  const { t } = useTranslation("integrations");
  const id = useId();
  const [copy, setCopy] = useState<"copied" | "failed" | null>(null);

  async function handleCopy() {
    setCopy((await copyText(value)) ? "copied" : "failed");
  }

  return (
    <div className="border-review bg-review-wash grid gap-3 rounded-md border border-dashed p-4">
      <p role="status" className="text-review font-medium">
        {t("secret.once")}
      </p>
      <label htmlFor={id} className="font-medium">
        {label}
      </label>
      <div className="flex flex-wrap gap-3">
        <input
          id={id}
          dir="ltr"
          readOnly
          // The form that had the focus is gone. Focusing also selects the secret.
          autoFocus
          value={value}
          onFocus={(event) => event.target.select()}
          className={cx(INPUT_CLASS, "min-w-0 flex-1 basis-64")}
        />
        <Button variant="secondary" onClick={() => void handleCopy()}>
          {t(copy === "copied" ? "secret.copied" : "secret.copy")}
        </Button>
        <Button
          onClick={() => {
            onDone();
            focusContent(); // This button is gone with the secret.
          }}
        >
          {t("secret.done")}
        </Button>
      </div>
      <p role="status" className={copy === "failed" ? "text-problem text-sm" : "sr-only"}>
        {copy === "copied" && t("secret.copied")}
        {copy === "failed" && t("secret.copyFailed")}
      </p>
    </div>
  );
}
