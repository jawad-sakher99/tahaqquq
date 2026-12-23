import { useEffect, useRef, type ReactNode } from "react";
import { Link } from "react-router";

interface AuthPageProps {
  title: string;
  intro?: ReactNode;
  /** For a page that replaces a form: moves the focus to the title, so a screen reader reads what happened. */
  announce?: boolean;
  children?: ReactNode;
}

export function AuthPage({ title, intro, announce = false, children }: AuthPageProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (announce) heading.current?.focus();
  }, [announce]);
  return (
    <section className="grid max-w-md gap-6 py-8 md:py-12">
      <div className="grid gap-2">
        <h1 ref={heading} tabIndex={-1} className="text-3xl outline-none">
          {title}
        </h1>
        {intro && <p className="text-ink-soft">{intro}</p>}
      </div>
      {children}
    </section>
  );
}

export function TextLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className="text-carbon rounded-sm font-medium underline underline-offset-4">
      {children}
    </Link>
  );
}
