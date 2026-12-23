import { useEffect, type ComponentProps } from "react";
import { useTranslation } from "react-i18next";

interface PageTitleProps extends ComponentProps<"h1"> {
  children: string;
  /** For a browser tab that should say something shorter than the heading. */
  tab?: string;
}

/** The heading of a page. The browser tab shows the same words. */
export function PageTitle({ children, tab = children, className = "text-3xl", ...rest }: PageTitleProps) {
  const { t } = useTranslation();
  const appName = t("appName");
  useEffect(() => {
    document.title = `${tab} | ${appName}`;
    return () => {
      document.title = appName;
    };
  }, [tab, appName]);
  return (
    <h1 className={`min-w-0 wrap-anywhere ${className}`} {...rest}>
      <bdi>{children}</bdi>
    </h1>
  );
}
