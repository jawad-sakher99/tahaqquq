import { useEffect, useRef, type ReactNode } from "react";
import { Link } from "react-router";
import { PageTitle } from "@/components/PageTitle";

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
    <section className="grid max-w-md gap-6 py-6">
      <div className="grid gap-2">
        <PageTitle ref={heading} tabIndex={-1} className="text-3xl outline-none">
          {title}
        </PageTitle>
        {intro && <p className="text-ink-soft">{intro}</p>}
      </div>
      {children}
    </section>
  );
}

const TEXT_LINK =
  "text-carbon inline-flex min-h-11 items-center rounded-sm font-medium underline underline-offset-4";

export function TextLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className={TEXT_LINK}>
      {children}
    </Link>
  );
}
