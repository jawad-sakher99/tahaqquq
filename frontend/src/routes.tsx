import type { RouteObject } from "react-router";
import { AppLayout, FirstPage, RequireSession } from "@/components/AppLayout";
import { NotFound } from "@/components/NotFound";
import { PublicLayout } from "@/components/PublicLayout";
import { ChooseOrganisation, NewOrganisation } from "@/features/organisations/ChooseOrganisation";
import { features } from "@/lib/navigation";

export const routes: RouteObject[] = [
  {
    path: "app",
    element: <RequireSession />,
    children: [
      {
        element: <PublicLayout />,
        children: [
          { index: true, element: <ChooseOrganisation /> },
          { path: "new", element: <NewOrganisation /> },
        ],
      },
      {
        path: ":organisationId",
        element: <AppLayout />,
        children: [
          { index: true, element: <FirstPage /> },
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
];
