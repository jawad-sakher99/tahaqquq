import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { SHORTCUTS } from "./useShortcuts";

export function KeyCap({ children }: { children: string }) {
  return (
    <kbd
      dir="ltr"
      className="border-field bg-surface text-ink inline-block min-w-6 rounded border px-1.5 text-center font-sans text-sm"
    >
      {children}
    </kbd>
  );
}

interface ShortcutsDialogProps {
  enabled: boolean;
  onEnabledChange: (enabled: boolean) => void;
  onClose: () => void;
}

export function ShortcutsDialog({ enabled, onEnabledChange, onClose }: ShortcutsDialogProps) {
  const { t } = useTranslation("review");
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      aria-labelledby="review-shortcuts-title"
      className="bg-surface text-ink backdrop:bg-ink/50 dark:backdrop:bg-paper/70 m-auto w-[min(28rem,calc(100vw-2rem))] rounded-lg p-5"
    >
      <h2 id="review-shortcuts-title" className="text-xl">
        {t("shortcuts.title")}
      </h2>
      <p className="text-ink-soft mt-1 text-sm">{t("shortcuts.hint")}</p>
      <dl className="divide-rule my-4 divide-y">
        {SHORTCUTS.map(({ command, cap }) => (
          <div key={command} className="flex items-center justify-between gap-4 py-2">
            <dt>{t(`shortcuts.${command}`)}</dt>
            <dd>
              <KeyCap>{cap}</KeyCap>
            </dd>
          </div>
        ))}
      </dl>
      <label className="flex min-h-11 items-center gap-3">
        <input
          type="checkbox"
          className="accent-carbon size-5"
          checked={enabled}
          onChange={(event) => onEnabledChange(event.target.checked)}
        />
        {t("shortcuts.enabled")}
      </label>
      <form method="dialog" className="mt-3">
        <Button type="submit" variant="secondary">
          {t("shortcuts.close")}
        </Button>
      </form>
    </dialog>
  );
}
