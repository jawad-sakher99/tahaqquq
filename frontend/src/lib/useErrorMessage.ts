import { useTranslation } from "react-i18next";
import { ApiError } from "./api";

/** Turns any error into a sentence for the user. A feature can add its own codes under `errors` in its namespace. */
export function useErrorMessage(namespace = "common") {
  const { t } = useTranslation(namespace);
  return (error: unknown): string => {
    const code = error instanceof ApiError ? error.code : "unknown";
    const requestId = (error instanceof ApiError && error.requestId) || "-";
    return t([`errors.${code}`, `common:errors.${code}`, "common:errors.unknown"], { requestId });
  };
}
