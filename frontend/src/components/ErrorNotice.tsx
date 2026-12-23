import { useTranslation } from "react-i18next";
import { useErrorMessage } from "@/lib/useErrorMessage";
import { Button } from "./Button";
import { Notice } from "./Notice";

interface ErrorNoticeProps {
  error: unknown;
  /** The feature whose own error codes can appear here. */
  namespace?: string;
  onRetry?: () => void;
}

export function ErrorNotice({ error, namespace, onRetry }: ErrorNoticeProps) {
  const { t } = useTranslation();
  const message = useErrorMessage(namespace);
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
