import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Notice } from "@/components/Notice";
import { useErrorMessage } from "@/lib/useErrorMessage";

/** ErrorNotice reads the common messages only; this one also knows the import codes. */
export function ImportError({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useTranslation();
  const message = useErrorMessage("imports");
  return (
    <Notice tone="problem">
      <p>{message(error)}</p>
      {onRetry && (
        <Button variant="danger" className="mt-3" onClick={onRetry}>
          {t("retry")}
        </Button>
      )}
    </Notice>
  );
}
