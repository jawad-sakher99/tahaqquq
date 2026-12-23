import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Notice } from "@/components/Notice";
import { api } from "@/lib/api";
import { useErrorMessage } from "@/lib/useErrorMessage";

export function DemoSignIn() {
  const { t } = useTranslation("demo");
  const message = useErrorMessage("demo");
  const client = useQueryClient();
  const open = useMutation({
    mutationFn: () => api("/auth/demo", { method: "POST" }),
    // useSession then asks who is signed in, and the sign-in page moves on.
    onSuccess: () => client.invalidateQueries({ queryKey: ["session"] }),
  });
  return (
    <section className="grid max-w-md justify-items-start gap-6 py-8 md:py-12">
      <div className="grid gap-2">
        <h1 className="text-3xl">{t("signIn.title")}</h1>
        <p className="text-ink-soft">{t("signIn.intro")}</p>
      </div>
      {open.isError && <Notice tone="problem">{message(open.error)}</Notice>}
      <Button busy={open.isPending} onClick={() => open.mutate()}>
        {t("signIn.action")}
      </Button>
    </section>
  );
}
