import { Notice } from "@/components/Notice";
import { useErrorMessage } from "@/lib/useErrorMessage";

/** Like ErrorNotice, with this feature's own error codes. */
export function Problem({ error }: { error: unknown }) {
  const message = useErrorMessage("organisations");
  return <Notice tone="problem">{message(error)}</Notice>;
}
