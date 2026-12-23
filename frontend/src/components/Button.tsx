import type { ComponentProps } from "react";
import { cx } from "@/lib/cx";

const BASE =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-md px-4 py-2 font-medium transition-colors " +
  "disabled:cursor-not-allowed disabled:opacity-55 aria-busy:cursor-progress aria-busy:opacity-55";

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
  onClick,
  "aria-disabled": ariaDisabled,
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled}
      // A disabled button drops the keyboard focus, so a busy one stays reachable and ignores the press.
      aria-disabled={busy || ariaDisabled}
      aria-busy={busy || undefined}
      onClick={busy ? (event) => event.preventDefault() : onClick}
      className={buttonClass(variant, className)}
      {...rest}
    />
  );
}
