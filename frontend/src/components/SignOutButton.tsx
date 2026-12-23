import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "@/lib/api";
import { Button } from "./Button";
import { ErrorNotice } from "./ErrorNotice";

export function SignOutButton() {
  const { t } = useTranslation("organisations");
  const signOut = useMutation({
    mutationFn: async () => {
      try {
        await api("/auth/sign-out", { method: "POST" });
      } catch (error) {
        // Already signed out is what the person asked for.
        if (!(error instanceof ApiError && error.status === 401)) throw error;
      }
    },
    // A full page load also drops everything this person had on screen or in memory.
    onSuccess: () => location.assign("/sign-in"),
  });
  return (
    <div className="grid gap-2">
      <Button
        variant="quiet"
        className="justify-self-start"
        busy={signOut.isPending}
        onClick={() => signOut.mutate()}
      >
        {t("shell.signOut")}
      </Button>
      {signOut.isError && <ErrorNotice error={signOut.error} />}
    </div>
  );
}
