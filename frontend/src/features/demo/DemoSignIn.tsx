import { useQueryClient } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { PageTitle } from "@/components/PageTitle";
import { api } from "@/lib/api";

export function DemoSignIn() {
  const { t } = useTranslation("demo");
  const client = useQueryClient();
  const open = useMutation({
    mutationFn: () => api("/auth/demo", { method: "POST" }),
    // useSession then asks who is signed in, and the sign-in page moves on.
    onSuccess: () => client.invalidateQueries({ queryKey: ["session"] }),
  });
  return (
    <section className="grid max-w-md justify-items-start gap-6 py-6">
      <div className="grid gap-2">
        <PageTitle>{t("signIn.title")}</PageTitle>
        <p className="text-ink-soft">{t("signIn.intro")}</p>
      </div>
      {open.isError && <ErrorNotice error={open.error} namespace="demo" />}
      <Button busy={open.isPending} onClick={() => open.mutate()}>
        {t("signIn.action")}
      </Button>
    </section>
  );
}
