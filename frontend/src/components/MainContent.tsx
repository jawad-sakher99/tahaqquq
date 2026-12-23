import { Suspense, useEffect, useRef, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ScrollRestoration, useLocation, useNavigation } from "react-router";
import { cx } from "@/lib/cx";
import { Loading } from "./Loading";

export function focusContent() {
  document.getElementById("content")?.focus({ preventScroll: true });
}

/** Not a plain #content link: that would replace the token some addresses hold after the #. */
export function SkipLink() {
  const { t } = useTranslation();
  return (
    <a
      href="#content"
      onClick={(event) => {
        event.preventDefault();
        document.getElementById("content")?.focus();
      }}
      className="bg-carbon text-on-carbon sr-only z-10 rounded-md px-4 py-2 focus:not-sr-only focus:absolute focus:m-2"
    >
      {t("skipToContent")}
    </a>
  );
}

/** The page area of every layout. A new page takes the focus, so keyboard and screen reader users start at its top. */
export function MainContent({ className, children }: { className: string; children: ReactNode }) {
  const { pathname } = useLocation();
  const loading = useNavigation().state !== "idle";
  const shown = useRef(pathname);

  useEffect(() => {
    if (shown.current === pathname) return;
    shown.current = pathname;
    focusContent();
  }, [pathname]);

  return (
    <main
      id="content"
      tabIndex={-1}
      aria-busy={loading || undefined}
      className={cx(
        "w-full outline-none transition-opacity aria-busy:opacity-60 aria-busy:delay-300",
        className,
      )}
    >
      <Suspense fallback={<Loading />}>{children}</Suspense>
      <ScrollRestoration />
    </main>
  );
}
