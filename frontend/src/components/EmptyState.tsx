import type { ReactNode } from "react";

/** Says why nothing is here and what to do next. */
export function EmptyState({ title, body, children }: { title: string; body: string; children?: ReactNode }) {
  return (
    <div className="grid max-w-prose justify-items-start gap-4 py-4">
      <div role="status" className="grid gap-2">
        <h2 className="text-xl">{title}</h2>
        <p className="text-ink-soft">{body}</p>
      </div>
      {children}
    </div>
  );
}
