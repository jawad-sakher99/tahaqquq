import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { Notice } from "@/components/Notice";
import { useErrorMessage } from "@/lib/useErrorMessage";

const MIN_PASSWORD = 10;
const MAX_PASSWORD = 128;

interface AuthFormProps {
  email?: boolean;
  password?: "current" | "new";
  submitLabel: string;
  busy: boolean;
  error: unknown;
  onSubmit: (values: { email: string; password: string }) => void;
}

export function AuthForm({ email = false, password, submitLabel, busy, error, onSubmit }: AuthFormProps) {
  const { t } = useTranslation("auth");
  const message = useErrorMessage("auth");
  const [invalid, setInvalid] = useState<{ email?: string; password?: string }>({});
  const [visible, setVisible] = useState(false);

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const values = {
      email: ((data.get("email") as string | null) ?? "").trim(),
      password: (data.get("password") as string | null) ?? "",
    };
    const problems: typeof invalid = {};
    if (email && !/^\S+@\S+\.\S+$/.test(values.email)) problems.email = t("invalid.email");
    const length = Array.from(values.password).length;
    if (password === "current" && length === 0) problems.password = t("invalid.passwordMissing");
    if (password === "new" && (length < MIN_PASSWORD || length > MAX_PASSWORD)) {
      problems.password = t("invalid.passwordLength", { min: MIN_PASSWORD, max: MAX_PASSWORD });
    }
    setInvalid(problems);
    const first = problems.email ? "email" : problems.password ? "password" : null;
    if (first) form.querySelector<HTMLInputElement>(`[name="${first}"]`)?.focus();
    else onSubmit(values);
  }

  return (
    <form noValidate onSubmit={submit} className="grid gap-5">
      {email && (
        <Field
          label={t("email")}
          name="email"
          type="email"
          dir="ltr"
          autoComplete={password ? "username" : "email"}
          maxLength={254}
          required
          error={invalid.email}
        />
      )}
      {password && (
        <div className="grid gap-2">
          <Field
            label={t(password === "new" ? "newPassword" : "password")}
            name="password"
            type={visible ? "text" : "password"}
            dir="ltr"
            autoComplete={password === "new" ? "new-password" : "current-password"}
            autoCapitalize="none"
            spellCheck={false}
            required
            hint={password === "new" ? t("passwordHint", { min: MIN_PASSWORD }) : undefined}
            error={invalid.password}
          />
          <label className="flex min-h-11 items-center gap-3 justify-self-start">
            <input
              type="checkbox"
              className="accent-carbon size-5"
              checked={visible}
              onChange={(event) => setVisible(event.target.checked)}
            />
            {t("showPassword")}
          </label>
        </div>
      )}
      {error ? (
        <Notice tone="problem">
          <p>{message(error)}</p>
        </Notice>
      ) : null}
      <Button type="submit" busy={busy}>
        {submitLabel}
      </Button>
    </form>
  );
}
