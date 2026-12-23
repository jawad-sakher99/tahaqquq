import { useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { INPUT_CLASS } from "@/components/Field";

/** Copies the message. If the browser refuses, the message appears so the person can copy it. */
export function ReminderButton({ name, message }: { name: string; message: string }) {
  const { t } = useTranslation("reports");
  const id = useId();
  const [result, setResult] = useState<{ message: string; copied: boolean } | null>(null);
  // A new amount or language makes a new message, which has not been copied yet.
  const current = result?.message === message ? result : null;

  async function copy() {
    const copied = await Promise.resolve()
      .then(() => navigator.clipboard.writeText(message))
      .then(
        () => true,
        () => false,
      );
    setResult({ message, copied });
  }

  return (
    <div className="grid gap-2">
      <Button variant="secondary" onClick={() => void copy()}>
        {t(current?.copied ? "reminder.copied" : "reminder.copy")}
        <span className="sr-only"> {name}</span>
      </Button>
      <span role="status" className="sr-only">
        {current?.copied && t("reminder.copied")}
      </span>
      {current && !current.copied && (
        <div className="grid gap-1.5">
          <label htmlFor={id} className="text-problem text-sm">
            {t("reminder.failed")}
          </label>
          <textarea
            id={id}
            readOnly
            rows={5}
            value={message}
            onFocus={(event) => event.target.select()}
            className={INPUT_CLASS}
          />
        </div>
      )}
    </div>
  );
}
