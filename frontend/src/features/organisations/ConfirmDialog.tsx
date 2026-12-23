import { useLayoutEffect, useId, useRef, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Button, type ButtonVariant } from "@/components/Button";
import { Problem } from "./Problem";

interface ConfirmDialogProps {
  title: string;
  action: string;
  variant?: ButtonVariant;
  busy: boolean;
  error: unknown;
  onConfirm: () => void;
  onClose: () => void;
  children: ReactNode;
}

/** Render it to open it. The browser keeps focus inside, closes on Escape and gives focus back. */
export function ConfirmDialog({
  title,
  action,
  variant = "danger",
  busy,
  error,
  onConfirm,
  onClose,
  children,
}: ConfirmDialogProps) {
  const { t } = useTranslation("organisations");
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  // A layout effect closes it while it is still in the page. Only then does the browser give focus back.
  useLayoutEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      aria-labelledby={titleId}
      onCancel={(event) => {
        // Closing is React's decision, so the dialog and the state never disagree.
        event.preventDefault();
        if (!busy) onClose();
      }}
      onClose={() => {
        // Browsers let a second Escape close it without asking.
        if (dialog.current && !dialog.current.open) onClose();
      }}
      className="border-field bg-surface text-ink m-auto w-[min(30rem,calc(100vw-2rem))] rounded-lg border p-5 backdrop:bg-black/50"
    >
      <form
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          onConfirm();
        }}
      >
        <h2 id={titleId} className="text-xl">
          {title}
        </h2>
        {children}
        {error != null && <Problem error={error} />}
        <div className="flex flex-wrap justify-end gap-3">
          <Button variant="secondary" disabled={busy} onClick={onClose}>
            {t("cancel")}
          </Button>
          <Button type="submit" variant={variant} busy={busy}>
            {action}
          </Button>
        </div>
      </form>
    </dialog>
  );
}
