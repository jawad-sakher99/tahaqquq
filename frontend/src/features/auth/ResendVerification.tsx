import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Notice } from "@/components/Notice";
import { api } from "@/lib/api";
import { useErrorMessage } from "@/lib/useErrorMessage";

export function ResendVerification({ email }: { email: string }) {
  const { t } = useTranslation("auth");
  const message = useErrorMessage("auth");
  const resend = useMutation({
    mutationFn: () => api<undefined>("/auth/resend-verification", { method: "POST", body: { email } }),
  });
  return (
    <div className="grid justify-items-start gap-3">
      <Button variant="secondary" busy={resend.isPending} onClick={() => resend.mutate()}>
        {t("resend.action")}
      </Button>
      {resend.isSuccess && <Notice tone="success">{t("resend.done")}</Notice>}
      {resend.isError && <Notice tone="problem">{message(resend.error)}</Notice>}
    </div>
  );
}
