import { Suspense } from "react";
import { Outlet, type RouteObject } from "react-router";
import { ErrorPage } from "@/components/ErrorPage";
import { PageLoading } from "@/components/Loading";
import { NotFound } from "@/components/NotFound";
import { PublicLayout } from "@/components/PublicLayout";
import { features } from "@/lib/navigation";

const appLayout = () => import("@/components/AppLayout");
const organisations = () => import("@/features/organisations/ChooseOrganisation");

// Pages are downloaded when they are opened. A payer never downloads the organiser's app.
export const routes: RouteObject[] = [
  {
    element: (
      <Suspense fallback={<PageLoading />}>
        <Outlet />
      </Suspense>
    ),
    HydrateFallback: PageLoading,
    ErrorBoundary: ErrorPage,
    children: [
      {
        path: "app",
        lazy: { Component: async () => (await appLayout()).RequireSession },
        children: [
          {
            element: <PublicLayout />,
            children: [
              { index: true, lazy: { Component: async () => (await organisations()).ChooseOrganisation } },
              { path: "new", lazy: { Component: async () => (await organisations()).NewOrganisation } },
            ],
          },
          {
            path: ":organisationId",
            lazy: { Component: async () => (await appLayout()).AppLayout },
            children: [
              { index: true, lazy: { Component: async () => (await appLayout()).FirstPage } },
              ...features.flatMap((feature) => feature.appRoutes ?? []),
              { path: "*", element: <NotFound /> },
            ],
          },
        ],
      },
      {
        element: <PublicLayout />,
        children: [
          ...features.flatMap((feature) => feature.publicRoutes ?? []),
          { path: "*", element: <NotFound /> },
        ],
      },
    ],
  },
];
