import { useId, useLayoutEffect, useRef, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Button, type ButtonVariant } from "./Button";
import { ErrorNotice } from "./ErrorNotice";
import { focusContent } from "./MainContent";

interface DialogProps {
  title: string;
  /** While something is being sent, Escape does nothing. */
  busy?: boolean;
  onClose: () => void;
  children: ReactNode;
}

/** Render it to open it. The browser keeps focus inside, closes on Escape and gives focus back. */
export function Dialog({ title, busy = false, onClose, children }: DialogProps) {
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  // A layout effect closes it while it is still in the page. Only then does the browser give focus back.
  useLayoutEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => {
      element?.close();
      // The button that opened it may be gone together with the deleted row.
      setTimeout(() => {
        if (document.activeElement === document.body) focusContent();
      });
    };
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
      <h2 id={titleId} className="mb-4 text-xl wrap-anywhere">
        {title}
      </h2>
      {children}
    </dialog>
  );
}

interface ConfirmDialogProps extends DialogProps {
  action: string;
  variant?: ButtonVariant;
  error: unknown;
  /** The feature whose own error codes can appear here. */
  namespace: string;
  onConfirm: () => void;
}

/** Asks once more before something that cannot be undone. */
export function ConfirmDialog({
  title,
  action,
  variant = "danger",
  busy = false,
  error,
  namespace,
  onConfirm,
  onClose,
  children,
}: ConfirmDialogProps) {
  const { t } = useTranslation();
  return (
    <Dialog title={title} busy={busy} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          onConfirm();
        }}
      >
        {children}
        {error != null && <ErrorNotice error={error} namespace={namespace} />}
        <div className="flex flex-wrap justify-end gap-3">
          {/* Not "Cancel": several of these dialogs cancel something. */}
          <Button variant="secondary" disabled={busy} onClick={onClose}>
            {t("close")}
          </Button>
          <Button type="submit" variant={variant} busy={busy}>
            {action}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
