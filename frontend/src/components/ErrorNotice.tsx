import { useTranslation } from "react-i18next";
import { useErrorMessage } from "@/lib/useErrorMessage";
import { Button } from "./Button";
import { Notice } from "./Notice";

export function ErrorNotice({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useTranslation();
  const message = useErrorMessage();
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
