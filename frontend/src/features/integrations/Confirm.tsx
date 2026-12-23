import { useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";

interface ConfirmProps {
  action: string;
  /** Names the thing for screen readers, because several rows have the same button. */
  what: string;
  question: string;
  busy: boolean;
  onConfirm: () => void;
}

/** A button that asks once more, in place, before something that cannot be undone. */
export function Confirm({ action, what, question, busy, onConfirm }: ConfirmProps) {
  const { t } = useTranslation("integrations");
  const id = useId();
  const [asking, setAsking] = useState(false);
  return (
    <>
      <Button
        variant="quiet"
        aria-expanded={asking}
        aria-controls={asking ? id : undefined}
        onClick={() => setAsking(!asking)}
      >
        {asking ? t("cancel") : action}
        <span className="sr-only"> {what}</span>
      </Button>
      {asking && (
        <div id={id} className="flex basis-full flex-wrap items-center gap-3">
          <p className="text-problem max-w-prose">{question}</p>
          <Button variant="danger" busy={busy} onClick={onConfirm}>
            {action}
            <span className="sr-only"> {what}</span>
          </Button>
        </div>
      )}
    </>
  );
}
