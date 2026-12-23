import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  Link,
  NavLink,
  Navigate,
  Outlet,
  matchPath,
  useLocation,
  useNavigate,
  useParams,
} from "react-router";
import { DemoBanner } from "@/features/demo/DemoBanner";
import { cx } from "@/lib/cx";
import { features } from "@/lib/navigation";
import {
  OrganisationProvider,
  useMyOrganisations,
  useOrganisation,
  type CurrentOrganisation,
  type OrganisationSummary,
} from "@/lib/organisation";
import { saveReturnPath } from "@/lib/returnPath";
import { useSession } from "@/lib/session";
import { useLiveUpdates } from "@/lib/useLiveUpdates";
import { Button } from "./Button";
import { ErrorNotice } from "./ErrorNotice";
import { LanguageSwitch } from "./LanguageSwitch";
import { Loading, PageLoading } from "./Loading";
import { MainContent, SkipLink, focusContent } from "./MainContent";
import { NotFound } from "./NotFound";
import { SignOutButton } from "./SignOutButton";
import { ThemeSwitch } from "./ThemeSwitch";

const allNavItems = features
  .flatMap((feature) => feature.navItems ?? [])
  .sort((first, second) => first.order - second.order);

// The names in the navigation live with their features. Asking for them together shows the menu in one piece.
const NAMESPACES = ["organisations", "auth", ...allNavItems.map((item) => item.label.split(":")[0] ?? "")];

function navItemsFor(organisation: CurrentOrganisation) {
  return allNavItems.filter((item) => organisation.can(item.permission));
}

/** Everything below needs a signed-in user. After sign-in, /app brings the person back to this page. */
export function RequireSession() {
  const { user, isLoading } = useSession();
  if (isLoading) return <PageLoading />;
  return user ? <Outlet /> : <ToSignIn />;
}

function ToSignIn() {
  const { pathname, search, hash } = useLocation();
  const navigate = useNavigate();
  useEffect(() => {
    // /app is where sign-in ends anyway.
    if (!matchPath("/app", pathname)) saveReturnPath(pathname + search + hash);
    void navigate("/sign-in", { replace: true });
  }, [navigate, pathname, search, hash]);
  return null;
}

export function AppLayout() {
  const { organisationId } = useParams();
  const organisations = useMyOrganisations();
  const current = organisations.data?.find((organisation) => organisation.id === organisationId);

  if (current) {
    return (
      <OrganisationProvider organisation={current}>
        <Shell organisations={organisations.data ?? []} />
      </OrganisationProvider>
    );
  }
  return (
    <main className="mx-auto max-w-5xl px-4 py-8">
      <DemoBanner />
      {organisations.isPending ? (
        <Loading />
      ) : organisations.isError ? (
        <ErrorNotice error={organisations.error} onRetry={() => void organisations.refetch()} />
      ) : (
        <NotFound />
      )}
    </main>
  );
}

/** The rail is the stub of the form: it stays while the slip beside it changes, along a perforated edge. */
function Shell({ organisations }: { organisations: OrganisationSummary[] }) {
  const { t } = useTranslation(NAMESPACES);
  const { user } = useSession();
  const organisation = useOrganisation();
  useLiveUpdates(organisation.id);
  const { key: page } = useLocation();
  // Remembering the page it was opened on closes the menu by itself after a navigation.
  const [menuOpenOn, setMenuOpenOn] = useState<string | null>(null);
  const menuOpen = menuOpenOn === page;

  return (
    <div className="lg:grid lg:min-h-dvh lg:grid-cols-[16rem_minmax(0,1fr)]">
      <SkipLink />
      <header className="border-field border-b border-dashed lg:sticky lg:top-0 lg:flex lg:h-dvh lg:flex-col lg:overflow-y-auto lg:border-e lg:border-b-0">
        <div className="flex items-center justify-between gap-3 px-4 py-3 lg:pt-6">
          <Link
            to={`/app/${organisation.id}`}
            className="text-carbon inline-flex min-h-11 items-center rounded-sm text-xl font-bold"
          >
            {t("appName")}
          </Link>
          <Button
            variant="secondary"
            className="lg:hidden"
            aria-expanded={menuOpen}
            aria-controls="menu"
            onClick={() => setMenuOpenOn(menuOpen ? null : page)}
          >
            {t("shell.menu")}
          </Button>
        </div>
        <div id="menu" className={cx("gap-5 pb-5 lg:flex lg:grow lg:flex-col", menuOpen ? "grid" : "hidden")}>
          <OrganisationSwitcher key={organisation.id} current={organisation} organisations={organisations} />
          <nav aria-label={t("shell.navigation")}>
            <ul className="grid">
              {navItemsFor(organisation).map((item) => (
                <li key={item.to}>
                  <NavLink
                    to={`/app/${organisation.id}/${item.to}`}
                    // On a phone the menu closes, also when this page is already open.
                    onClick={focusContent}
                    className={({ isActive }) =>
                      cx(
                        "flex min-h-11 items-center border-e-4 px-4 py-2 -outline-offset-2 transition-colors",
                        isActive
                          ? "border-carbon text-carbon font-semibold"
                          : "text-ink hover:bg-carbon-wash border-transparent",
                      )
                    }
                  >
                    {t(item.label)}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
          <div className="grid justify-items-start lg:mt-auto">
            <LanguageSwitch />
            <ThemeSwitch />
            <SignOutButton />
            {user && (
              <p className="text-ink-soft max-w-full px-4 pt-1 text-sm break-all">
                <bdi dir="ltr">{user.email}</bdi>
              </p>
            )}
          </div>
        </div>
      </header>
      <MainContent className="mx-auto max-w-6xl px-4 pt-6 pb-16 sm:px-8 lg:pt-8">
        <DemoBanner />
        <Outlet />
      </MainContent>
    </div>
  );
}

function OrganisationSwitcher({
  current,
  organisations,
}: {
  current: CurrentOrganisation;
  organisations: OrganisationSummary[];
}) {
  const { t } = useTranslation("organisations");
  const linkClass = "hover:bg-carbon-wash flex min-h-11 items-center rounded-md px-3 py-2 break-words";
  return (
    <details className="px-4">
      <summary className="border-field bg-surface min-h-11 cursor-pointer rounded-md border px-3 py-2">
        <span className="sr-only">{t("shell.organisation")} </span>
        <bdi className="font-medium break-words">{current.name}</bdi>
      </summary>
      <ul className="border-rule mt-1 grid border-b pb-1">
        {organisations
          .filter((organisation) => organisation.id !== current.id)
          .map((organisation) => (
            <li key={organisation.id}>
              <Link to={`/app/${organisation.id}`} className={linkClass}>
                <bdi>{organisation.name}</bdi>
              </Link>
            </li>
          ))}
        <li>
          <Link to="/app/new" className={cx(linkClass, "text-carbon font-medium")}>
            {t("new.link")}
          </Link>
        </li>
      </ul>
    </details>
  );
}

/** /app/:organisationId opens the first page this member may see. */
export function FirstPage() {
  const [first] = navItemsFor(useOrganisation());
  return first ? <Navigate to={first.to} replace /> : <NotFound />;
}
