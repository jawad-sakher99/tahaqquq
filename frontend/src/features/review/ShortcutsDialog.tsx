import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Dialog } from "@/components/Dialog";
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
  return (
    <Dialog title={t("shortcuts.title")} onClose={onClose}>
      <p className="text-ink-soft text-sm">{t("shortcuts.hint")}</p>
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
      <div className="mt-3 flex justify-end">
        <Button variant="secondary" onClick={onClose}>
          {t("close")}
        </Button>
      </div>
    </Dialog>
  );
}
