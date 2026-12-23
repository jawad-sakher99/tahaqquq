import type { ComponentProps } from "react";
import { cx } from "@/lib/cx";

const BASE =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-md px-4 py-2 font-medium transition-colors " +
  "disabled:cursor-not-allowed disabled:opacity-55";

const VARIANTS = {
  primary: "bg-carbon text-on-carbon hover:bg-carbon-strong",
  secondary: "border border-field bg-surface text-ink hover:bg-carbon-wash",
  quiet: "text-carbon hover:bg-carbon-wash",
  danger: "border border-problem bg-surface text-problem hover:bg-problem-wash",
};

export type ButtonVariant = keyof typeof VARIANTS;

/** For links that look like buttons. */
export function buttonClass(variant: ButtonVariant = "primary", className?: string) {
  return cx(BASE, VARIANTS[variant], className);
}

interface ButtonProps extends ComponentProps<"button"> {
  variant?: ButtonVariant;
  busy?: boolean;
}

export function Button({
  variant,
  busy = false,
  disabled,
  className,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={busy || disabled}
      aria-busy={busy || undefined}
      className={buttonClass(variant, className)}
      {...rest}
    />
  );
}
