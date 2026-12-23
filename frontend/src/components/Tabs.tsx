import { Link } from "react-router";
import { cx } from "@/lib/cx";

interface Tab {
  /** The query string of the view, for example "?status=open". */
  to: string;
  label: string;
  current: boolean;
  count?: number | undefined;
}

/** Links between the views of one page. */
export function Tabs({ label, tabs }: { label: string; tabs: Tab[] }) {
  return (
    <nav aria-label={label} className="border-rule flex flex-wrap gap-x-2 border-b">
      {tabs.map((tab) => (
        <Link
          key={tab.to}
          to={tab.to}
          aria-current={tab.current ? "page" : undefined}
          className={cx(
            "-mb-px inline-flex min-h-11 items-center gap-2 border-b-2 px-3 -outline-offset-2",
            tab.current
              ? "border-carbon text-carbon font-medium"
              : "text-ink-soft hover:text-ink border-transparent",
          )}
        >
          {tab.label}
          {tab.count !== undefined && <span className="tabular-nums">{tab.count}</span>}
        </Link>
      ))}
    </nav>
  );
}
