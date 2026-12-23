import { useId, type ComponentProps } from "react";
import { cx } from "@/lib/cx";

export const INPUT_CLASS =
  "min-h-11 w-full rounded-md border border-field bg-surface px-3 py-2 text-ink " +
  "placeholder:text-ink-soft aria-invalid:border-problem disabled:opacity-60";

interface FieldProps extends ComponentProps<"input"> {
  label: string;
  hint?: string | undefined;
  error?: string | undefined;
}

export function Field({ label, hint, error, className, ...input }: FieldProps) {
  const id = useId();
  const noteId = `${id}-note`;
  const note = error ?? hint;
  return (
    <div className="grid gap-1.5">
      <label htmlFor={id} className="font-medium">
        {label}
      </label>
      <input
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={note ? noteId : undefined}
        className={cx(INPUT_CLASS, className)}
        {...input}
      />
      {note && (
        <p id={noteId} className={cx("text-sm", error ? "text-problem" : "text-ink-soft")}>
          {note}
        </p>
      )}
    </div>
  );
}
